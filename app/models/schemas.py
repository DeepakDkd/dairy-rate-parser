from typing import Literal
from pydantic import BaseModel, Field, model_validator


MilkType = Literal["COW", "BUFFALO"]
MilkTypeInput = Literal["AUTO", "COW", "BUFFALO"]
RateMethod = Literal["FAT_LR", "FAT_SNF"]
RateMethodInput = Literal["FAT_LR", "FAT_SNF", "AUTO"]


class ParseJobRequest(BaseModel):
    """Input job payload dispatched by Next.js to /api/v1/parse."""

    job_id: str = Field(..., min_length=1)
    dairy_id: int = Field(..., gt=0)
    milk_type: MilkTypeInput = "AUTO"
    method: RateMethodInput = "FAT_LR"
    file_urls: list[str] = Field(default_factory=list)
    file_url: str | None = None
    webhook_url: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def normalize_file_urls(self) -> "ParseJobRequest":
        if not self.file_urls and self.file_url:
            self.file_urls = [self.file_url]
        if not self.file_urls:
            raise ValueError("Provide at least one URL in file_urls.")
        return self


class ParseAcceptedResponse(BaseModel):
    """Immediate 202 Accepted acknowledgement."""

    job_id: str
    status: Literal["QUEUED"] = "QUEUED"
    message: str = "Rate chart parsing initiated in background."


class FatRange(BaseModel):
    """Continuous Fat % axis summary for a parsed section."""

    min: float
    max: float
    step: float


class FlaggedCell(BaseModel):
    """Single cell flagged during OCR or mathematical validation."""

    page: int = 1
    fat: float
    x: float
    value: float
    suggested_value: float | None = None
    confidence: float
    reason: str


class RateSection(BaseModel):
    """Single milk-type section (COW or BUFFALO) in the parsed rate chart."""

    milk_type: MilkType
    banner_text: str | None = None
    fat_range: FatRange
    x_values: list[float]
    grid: dict[str, dict[str, float]]
    flagged_cells: list[FlaggedCell] = Field(default_factory=list)


class WebhookPayload(BaseModel):
    """Final callback payload POSTed back to Next.js /api/rate-chart/webhook."""

    job_id: str
    dairy_id: int
    status: Literal["READY_FOR_REVIEW", "FAILED"]
    method: RateMethod
    axis_x: Literal["LR", "SNF"]
    axis_y: Literal["FAT"] = "FAT"
    source_pages: int
    confidence_score: float
    sections: list[RateSection] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error_message: str | None = None
