"""Mix approved recordings using scene-local storyboard cues. Paths come from the renderer, never from prompts."""
import subprocess
import numpy as np


def mix_storyboard(board, assets, output, rate=48000):
    scenes = board["scenes"]
    total = round(sum(float(s["seconds"]) for s in scenes)*rate)
    mix = np.zeros((total, 2), np.float32)
    music = np.zeros_like(mix)
    fx = np.zeros_like(mix)
    gain = np.ones(total, np.float32)
    tracks = {}

    def track(key):
        if key not in tracks:
            if key not in assets:
                raise ValueError(f"Missing recorded asset for {key}")
            data = subprocess.check_output(["ffmpeg","-v","error","-i",str(assets[key]),"-ar",str(rate),
                "-ac","2","-f","f32le","-"],timeout=90)
            tracks[key] = np.frombuffer(data, dtype="<f4").reshape(-1,2)
        return tracks[key]

    def level(x, db):
        rms = max(float(np.sqrt(np.mean(x*x))), 1e-6)
        return x * min(10**(db/20)/rms, .74/max(float(np.abs(x).max()),1e-6))

    levels = []
    now = 0
    for scene in scenes:
        end = now + float(scene["seconds"])
        a,b = round(now*rate),round(end*rate)
        audio = scene.get("audio") or {}
        factor = 0.0
        if str(audio.get("music","silence")).strip().lower() not in ("silence","none","off",""):
            bed = track(audio.get("music_asset","score"))[a:b]
            if len(bed)!=b-a:
                raise ValueError("Score must cover the complete scene")
            factor = min(10**(min(-14,float(audio["music_db"]))/20) / max(1e-6,float(np.sqrt(np.mean(bed*bed)))), 4)
            music[a:b] = bed
        levels.append((a,b,factor))
        for kind in ("effects","dialogue"):
            for cue in audio.get(kind,[]):
                i = round((now+cue["start"])*rate)
                j = round((now+cue["end"])*rate)
                if not a<=i<j<=b:
                    raise ValueError("Audio cue outside scene")
                speech = kind=="dialogue"
                key = (cue["speaker"],cue["voice"],cue["text"]) if speech else cue["cue"]
                src = track(key)
                if speech and len(src)>j-i+rate*.05:
                    raise ValueError(f"Recording longer than its dialogue slot: {key}")
                length = min(j-i,len(src))
                if not length:
                    raise ValueError("Empty audio asset")
                clip = level(src[:length], -19 if speech else min(-18,float(cue["db"])))
                fade = min(length//2,round(.012*rate))
                if fade:
                    clip[:fade] *= np.linspace(0,1,fade)[:,None]
                    clip[-fade:] *= np.linspace(1,0,fade)[:,None]
                target = mix if speech else fx
                target[i:i+length] += clip
                if speech:
                    # Lower the bed before the first consonant and recover after the line.
                    lo,hi = max(0,i-round(.22*rate)),min(total,j+round(.42*rate))
                    floor = 10**(min(-10,float(audio["duck_db"]))/20)
                    curve = np.interp(np.arange(lo,hi),[lo,i,j,hi],[1,floor,floor,1])
                    gain[lo:hi] = np.minimum(gain[lo:hi],curve)
        now=end
    # Ramp a continuous bed between levels. Keep silent scenes completely silent.
    for k,(a,b,factor) in enumerate(levels):
        if not factor:
            continue
        before = levels[k-1][2] if k else 0
        after = levels[k+1][2] if k+1<len(levels) else 0
        width = min(round(.42*rate),(b-a)//2)
        music[a:b] *= np.interp(np.arange(b-a),[0,width,b-a-width,b-a],
            [(before+factor)/2 if before else 0, factor, factor, (after+factor)/2 if after else 0])[:,None]
    mix += music*gain[:,None] + fx*np.sqrt(gain[:,None])
    mix *= min(1,.85/max(float(np.abs(mix).max()),1e-6))
    subprocess.run(["ffmpeg","-y","-v","error","-f","f32le","-ar",str(rate),"-ac","2","-i","-",
        "-af","loudnorm=I=-16:LRA=9:TP=-1.5","-ar",str(rate),"-c:a","aac","-b:a","256k",str(output)],
        input=mix.tobytes(),check=True,timeout=120)
