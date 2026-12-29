"""Hardware choices are operator inputs, never Velona output."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

VRAM = {"T4": 16, "L4": 24, "RTX 4090": 24, "RTX 5090": 32, "A100": 80, "H100": 80}
SMALL = "engineerA314/Wan2.1-Fun-V1.1-1.3B-InP-Diffusers"
CINEMA = "Wan-AI/Wan2.2-I2V-A14B-Diffusers"
LARGE = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"


class Hardware(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    gpu: Literal["T4", "L4", "RTX 4090", "RTX 5090", "A100", "H100", "Other CUDA"]
    vram: int = Field(ge=16, le=512)
    ram: int | None = Field(default=None, ge=12, le=8192)

    @model_validator(mode="after")
    def check_memory(self):
        if self.gpu in VRAM and self.vram > VRAM[self.gpu]:
            raise ValueError(
                f"Enter available VRAM on one {self.gpu} card (up to {VRAM[self.gpu]} GB)."
            )
        return self

    def profile(self, quality=None):
        high = self.vram >= 24 and (self.ram is None or self.ram >= 24)
        if quality == "cinema":
            if self.vram < 24 or (self.ram or 0) < 64:
                raise ValueError(
                    "Cinema requires at least 24 GB GPU VRAM and 64 GB system RAM. Enter both."
                )
            return dict(
                **self.model_dump(),
                quality=quality,
                repo=CINEMA,
                model="Wan 2.2 I2V A14B",
                fps=16,
                steps=50,
                sizes=[[720, 1280, 3], [576, 1024, 2], [480, 832, 1]],
                offload=True,
                max_seconds=2 if self.vram < 32 else 3,
                reason="A14B with FP8 weight storage, BF16 computation and CPU offload. Requires a compatible GPU and 64 GB host RAM.",
            )
        if quality == "high" and not high:
            raise ValueError("High requires at least 24 GB VRAM and 24 GB system RAM.")
        if quality == "standard":
            high = False
        if quality not in (None, "standard", "high"):
            raise ValueError("Unknown order quality.")
        offload = high and self.vram < 32
        return dict(
            **self.model_dump(),
            quality=quality,
            repo=LARGE if high else SMALL,
            model="Wan 2.2 TI2V 5B" if high else "Wan 2.1 Fun 1.3B",
            fps=24 if high else 12,
            steps=50 if high else 40,
            sizes=(
                [[704, 1280, 3], [576, 1024, 2], [448, 800, 1]]
                if high
                else [[448, 800, 3], [368, 656, 2], [288, 512, 1]]
            ),
            offload=offload,
            max_seconds=3 if offload else 4,
            reason=(
                "Standard uses the 1.3B model selected by the customer."
                if quality == "standard"
                else "5B with CPU offload and shorter clips to limit peak VRAM."
                if offload
                else "5B with GPU residency when free memory permits."
                if high
                else "1.3B because selected system RAM is below 24 GB."
                if self.vram >= 24
                else "1.3B for the selected VRAM budget."
            ),
        )
