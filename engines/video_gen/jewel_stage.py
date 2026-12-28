"""Royal Gems macro stage. Coordinates are in reference-plane units, +Z toward lens."""

import sys
import numpy as np
import cv2


VERT = """#version 330
in vec3 pos, normal;
in vec2 uv;
in float kind;
uniform mat4 vp;
uniform float flip;
out vec3 P,N;
out vec2 tex;
flat out int material;
void main(){
    P=pos; P.x+=gl_InstanceID==0 ? -56.:56.;
    N=normal; tex=uv; material=int(kind);
    vec3 point=P;
    if(flip<0.) point.y=-192.-point.y;
    gl_Position=vp*vec4(point,1.);
}
"""
FRAG = """#version 330
in vec3 P,N;
in vec2 tex;
flat in int material;
uniform vec3 eye;
uniform float time,flip;
uniform sampler2D reference;
out vec4 color;
const float PI=3.14159265;
vec3 softbox(vec3 n,vec3 v,vec3 l,vec3 F0,float rough){
    vec3 h=normalize(l+v);
    float nv=max(.001,dot(n,v)),nl=max(0.,dot(n,l)),nh=max(0.,dot(n,h));
    float a2=pow(rough,4.);
    float d=a2/(PI*pow(1.+nh*nh*(a2-1.),2.));
    float k=pow(rough+1.,2.)/8.;
    float g=nv/(nv*(1.-k)+k)*nl/(nl*(1.-k)+k);
    vec3 f=F0+(1.-F0)*pow(1.-max(0.,dot(v,h)),5.);
    return d*f*g/(4.*nv);
}
void main(){
    vec3 n=normalize(N),v=normalize(eye-P),r=reflect(-v,n);
    float x=sin(time*5.-1.4)*.86-P.x*.002;
    vec3 l=normalize(vec3(x,.6,1.));
    vec3 gold=vec3(.91,.37,.075);
    vec3 base=texture(reference,tex).rgb;
    float light=.019+.29*max(0.,r.y)+.55*pow(max(0.,-r.y),7.);
    light+=1.8*smoothstep(.78,.96,abs(r.x))+.85*smoothstep(.28,.34,r.x)*smoothstep(-.57,-.5,-r.x);
    vec3 c=gold*light+softbox(n,v,l,gold,.33)*1.1+softbox(n,v,normalize(vec3(-1.,.25,.55)),gold,.24);
    if(material==1){
        float fac=.65+.65*abs(r.x)+.23*r.y;
        c=pow(base,vec3(2.2))*fac+vec3(.022)+softbox(n,v,l,vec3(.12),.17)*2.5;
        c+=vec3(1.,.92,.75)*pow(max(dot(r,normalize(vec3(-.75,.3,.75))),0.),60.);
    }
    c=pow(1.-exp(-c*1.25),vec3(.45455));
    // Retain the approved warm reflections on the stud beneath the moving softbox.
    if(material==0 && P.y>53.) c=mix(c,base,.54);
    if(flip<0.) c*=.26*clamp(1.-(P.y+96.)/95.,0.,1.);
    color=vec4(c,1.);
}
"""
# The background texture carries the static velvet lighting and contact shadows.
BACK = """#version 330
uniform sampler2D plate;
uniform vec2 size;
uniform float haze,elapsed,emission;
out vec4 color;
void main(){
    vec2 p=gl_FragCoord.xy/size;
    p.y=1.-p.y;
    vec3 c=texture(plate,p).rgb;
    // Single scattering approximation for a narrow shaft above the display.
    float ray=0.;
    if(haze>0.){
        for(int i=0;i<12;i++){
            float z=(float(i)+.5)/12.;
            float dx=p.x-.08-p.y*.54-z*.11;
            ray+=exp(-30.*dx*dx-3.*p.y-1.4*z)/12.;
        }
    }
    vec2 lamp=vec2((p.x-.945)*.56,p.y-.163);
    c+=emission*vec3(1.,.49,.14)*exp(-300.*dot(lamp,lamp))*(.9+.08*sin(26.*elapsed)+.02*sin(61.*elapsed));
    color=vec4(c+vec3(1.,.65,.24)*haze*ray,1.);
}
"""


def jewel_mesh():
    pieces = []

    def grid(p, kind=0, flat=False):
        idx = np.arange(p.shape[0] * p.shape[1]).reshape(p.shape[:2])
        ids = np.stack(
            [
                idx[:-1, :-1],
                idx[1:, :-1],
                idx[1:, 1:],
                idx[:-1, :-1],
                idx[1:, 1:],
                idx[:-1, 1:],
            ],
            axis=-1,
        ).reshape(-1, 3)
        v = p.reshape(-1, 3)[ids]
        n = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
        if flat:
            n[n[:, 2] < 0] *= -1
            n = np.repeat(n, 3, axis=0)
        else:
            total = np.zeros_like(p.reshape(-1, 3))
            np.add.at(total, ids.ravel(), np.repeat(n, 3, axis=0))
            total = total.reshape(p.shape)
            total[:, 0] = total[:, -1] = total[:, 0] + total[:, -1]
            n = total.reshape(-1, 3)[ids.ravel()]
        n /= np.maximum(1e-9, np.linalg.norm(n, axis=1, keepdims=True))
        v = v.reshape(-1, 3)
        uv = np.column_stack(((177 + v[:, 0]) / 468, (311 - v[:, 1]) / 832))
        pieces.append(np.column_stack((v, n, uv, np.full(len(v), kind))))

    def tube(path, r):
        tangent = np.roll(path, -1, axis=0) - np.roll(path, 1, axis=0)
        tangent /= np.maximum(1e-9, np.linalg.norm(tangent, axis=1, keepdims=True))
        axis = np.cross(tangent, [0, 0, 1])
        axis /= np.maximum(1e-9, np.linalg.norm(axis, axis=1, keepdims=True))
        b = np.cross(tangent, axis)
        t = np.linspace(0, -2 * np.pi, 17)[None, :, None]
        p = path[:, None, :] + r * (
            axis[:, None, :] * np.cos(t) + b[:, None, :] * np.sin(t)
        )
        grid(np.concatenate((p, p[:1])))

    s = np.linspace(0, 2 * np.pi, 97)[None, :]
    t = np.linspace(0.001, np.pi - 0.001, 49)[:, None]
    grid(
        np.stack(
            [
                17 * np.sin(t) * np.cos(s),
                70 + 17 * np.sin(t) * np.sin(s),
                20 + 17 * np.cos(t) + 0 * s,
            ],
            -1,
        )
    )
    a = np.arange(96) * np.pi / 48
    tube(np.array([8 * np.cos(a), 32 + 9 * np.sin(a), 17 + 0 * a]).T, 2.25)
    tube(np.array([2 * np.cos(a), 46 + 11 * np.sin(a), 18 + 5 * np.cos(a)]).T, 2.1)
    for scale, r, z in [(1, 3.5, 13), (0.91, 1.6, 15)]:
        tube(
            np.array(
                [
                    29 * scale * np.sin(a) * (1 - 0.39 * np.cos(a)),
                    -29 + scale * (53 * np.cos(a) + 5 * np.cos(2 * a)),
                    z + 0 * a,
                ]
            ).T,
            r,
        )
    rings = []
    for i, (scale, z) in enumerate(
        [(1.0, 13.0), (0.88, 19.0), (0.62, 24.0), (0.43, 26.0), (0.001, 26.0)]
    ):
        u = np.linspace(0, 2 * np.pi, 25) + i % 2 * np.pi / 24
        rings.append(
            np.array(
                [
                    24 * scale * np.sin(u) * (1 - 0.23 * np.cos(u)),
                    -40 + scale * 36 * np.cos(u),
                    z + 0 * u,
                ]
            ).T
        )
    grid(np.array(rings), 1, True)
    return np.concatenate(pieces).astype("f4")


def bake_plate(ref, polished):
    h, w = ref.shape[:2]
    y, x = np.mgrid[:h, :w] * 468 / w
    y = y.astype("f4")
    x = x.astype("f4")
    # Sample only unoccupied fabric from the lower face of the reference.
    velvet = cv2.remap(
        ref,
        x * w / 468,
        (435 + 0.44 * (y - 180) + 16 * np.sin(x / 63)) * w / 468,
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT,
    )
    light = (
        0.85
        + 1.38 * np.exp(-(((y - 249 - 21 * np.sin(x / 55)) / 31) ** 2))
        + 0.84 * np.exp(-(((y - 415 + 32 * np.cos(x / 72)) / 28) ** 2))
    )
    light += np.random.default_rng(22).normal(0, 0.11, x.shape)
    for cx in [178, 290]:
        for cy, rx, ry in [(250, 21, 18), (354, 34, 47)]:
            light *= 1 - 0.90 * np.exp(
                -(((x - cx - 4) / rx) ** 2) - ((y - cy) / ry) ** 2
            )
    mask = np.clip((y - 193) / 26, 0, 1)[:, :, None]
    image = ref * (1 - mask) + velvet * light[:, :, None] * mask
    if polished:
        image[y > 407] *= 0.44
    return np.clip(image, 0, 255).astype("uint8")


def draw_stage(reference, width=1080, frames=150, options=None):
    import moderngl as gl

    options = options or {}
    polished = options.get("surface") == "polished"
    ctx = gl.create_standalone_context(
        **({"backend": "egl"} if sys.platform.startswith("linux") else {})
    )
    print("3D device", ctx.info["GL_RENDERER"])
    wh = (width, width * 16 // 9)
    fbo = ctx.simple_framebuffer(
        wh, components=3, samples=4 if ctx.max_samples >= 4 else 0
    )
    target = ctx.simple_framebuffer(wh, components=3)
    ref = cv2.cvtColor(cv2.imread(str(reference)), cv2.COLOR_BGR2RGB)
    ref = cv2.resize(ref, (936, 1664))
    textures = []
    for unit, im in enumerate([ref, bake_plate(ref, polished)]):
        texture = ctx.texture((936, 1664), 3, im.tobytes())
        textures.append(texture)
        texture.use(unit)
    bg = ctx.program(
        vertex_shader="""#version 330
    void main(){vec2 v=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(2.*v-1.,.999,1.);}""",
        fragment_shader=BACK,
    )
    bg["plate"] = 1
    bg["size"] = wh
    bg["haze"] = options.get("haze", 0.0)
    bg["emission"] = 0.14 if options.get("emissive", True) else 0.0
    screen = ctx.vertex_array(bg, [])
    dust = ctx.program(
        vertex_shader="""#version 330
    uniform float seconds;
    out vec2 coord;
    out float intensity;
    float rnd(float x){return fract(sin(x*71.34)*1417.97);}
    void main(){
      float id=float(gl_InstanceID+1);
      coord=vec2((gl_VertexID<<1)&2,gl_VertexID&2)*2.-1.;
      float radius=.001+.006*rnd(id+91.);
      vec2 center=vec2(1.95*rnd(id)-.975,.58+.4*rnd(id+42.));
      center+=vec2(.014*sin(seconds+id),seconds*(.009+.008*rnd(id)));
      intensity=.06+.07*sin(id+seconds);
      gl_Position=vec4(center+coord*radius*vec2(1.,.5625),0.,1.);
    }""",
        fragment_shader="""#version 330
    in vec2 coord; in float intensity; out vec4 color;
    void main(){color=vec4(1.,.73,.44,max(0.,intensity)*(1.-smoothstep(.05,1.,length(coord))));}""",
    )
    motes = ctx.vertex_array(dust, [])
    prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
    geo = ctx.vertex_array(
        prog,
        [
            (
                ctx.buffer(jewel_mesh().tobytes()),
                "3f 3f 2f 1f",
                "pos",
                "normal",
                "uv",
                "kind",
            )
        ],
    )
    ctx.enable(gl.DEPTH_TEST)

    def unit(v):
        return v / np.linalg.norm(v)

    try:
        for i in range(frames):
            t = i / max(frames - 1, 1)
            ease = t * t * (3 - 2 * t)
            eye = np.array([-124 + 173 * ease, 38 - 26 * ease, 945 + 145 * ease])
            z = unit(eye)
            x = unit(np.cross([0, 1, 0], z))
            y = np.cross(z, x)
            view = np.eye(4)
            view[:3, :3] = np.stack([x, y, z])
            view[:3, 3] = -view[:3, :3] @ eye
            proj = np.array(
                [
                    [4.63, 0, 0, 0],
                    [0, 2.604, -0.252, 0],
                    [0, 0, -1.01, -20],
                    [0, 0, -1, 0],
                ]
            )
            fbo.use()
            fbo.clear(depth=1)
            bg["elapsed"] = t
            screen.render(vertices=3)
            if options.get("particles", False):
                ctx.disable(gl.DEPTH_TEST)
                ctx.enable(gl.BLEND)
                dust["seconds"] = t * 5.0
                motes.render(vertices=3, instances=42)
                ctx.disable(gl.BLEND)
                ctx.enable(gl.DEPTH_TEST)
            prog["vp"].write((proj @ view).T.astype("f4").tobytes())
            prog["eye"] = tuple(eye)
            prog["time"] = t
            for side in [-1.0, 1.0] if polished else [1.0]:
                prog["flip"] = side
                geo.render(instances=2)
            ctx.copy_framebuffer(target, fbo)
            arr = np.frombuffer(
                target.read(components=3, alignment=1), np.uint8
            ).reshape(wh[1], wh[0], 3)
            yield np.ascontiguousarray(arr[::-1, :, ::-1])
    finally:
        ctx.release()


def render_jewels(reference, target, options):
    """Render only an explicitly chosen matching reference, never replace an arbitrary product."""
    import os
    import subprocess
    import tempfile
    from pathlib import Path

    path = Path(target)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        output = Path(temp) / "earrings.mp4"
        with subprocess.Popen(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-s",
                "1080x1920",
                "-r",
                "30",
                "-i",
                "-",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "fast",
                "-crf",
                "13",
                str(output),
            ],
            stdin=subprocess.PIPE,
        ) as proc:
            for frame in draw_stage(reference, 1080, 150, options):
                proc.stdin.write(frame.tobytes())
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("Failed to encode the 3D shot")
        os.replace(output, path)
