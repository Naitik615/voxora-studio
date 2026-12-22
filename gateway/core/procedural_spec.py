"""Shared, bounded input contract; no geometry or ML imports in the gateway."""
from typing import Literal
from pydantic import BaseModel, Field, model_validator


class Dimension(BaseModel):
    value: float = Field(gt=0, le=300, allow_inf_nan=False)
    source: Literal['measured', 'estimated'] = 'estimated'


class ProceduralSpec(BaseModel):
    template: Literal['oval_pendant', 'hoop']
    width_mm: Dimension
    height_mm: Dimension
    depth_mm: Dimension
    band_mm: Dimension = Field(default_factory=lambda: Dimension(value=2))
    stone_count: int = Field(default=0, ge=0, le=80, strict=True)
    stone_diameter_mm: Dimension = Field(default_factory=lambda: Dimension(value=2))
    metal_color: str = Field(default='#C9A34E', pattern=r'^#[0-9a-fA-F]{6}$')
    stone_color: str = Field(default='#E8EEF5', pattern=r'^#[0-9a-fA-F]{6}$')
    layout_reviewed: bool

    @model_validator(mode='after')
    def validate_geometry(self):
        if not self.layout_reviewed:
            raise ValueError('Review the template, stone count, layout and colors against your photographs first.')
        smallest = min(self.width_mm.value, self.height_mm.value)
        if self.depth_mm.value >= smallest / 2:
            raise ValueError('These templates require a thin piece; depth must be less than half its width and height.')
        if self.template == 'hoop' and self.band_mm.value >= smallest / 2:
            raise ValueError('Band width must leave an opening in the hoop.')
        if self.stone_count:
            if self.template == 'hoop':
                raise ValueError('Stones are currently supported only on the oval pendant template.')
            # Conservative spacing on the ellipse: never silently discard overlapping stones.
            import math
            radius = smallest * .35
            spacing = 2 * radius * math.sin(math.pi / self.stone_count) if self.stone_count > 1 else smallest
            if self.stone_diameter_mm.value > min(spacing * .85, smallest * .2):
                raise ValueError('Stones overlap or exceed the template margin. Reduce their size or count.')
        return self
