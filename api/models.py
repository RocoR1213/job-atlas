"""业务页共用的筛选、求职条件和名单重放参数。"""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Profile(Model):
    degree: Literal["大专","本科","研究生","硕士","博士"] | None = None
    year: int | None = None
    fresh: bool | None = None
    student: bool | None = None
    experience: int | None = Field(None, ge=0)
    months: int | None = Field(None, ge=0)
    days: int | None = Field(None, ge=0, le=7)
    # 空数组表示从零开始，省略技能时只判断基本条件。
    known: list[str] | None = None


class Query(Model):
    version: str | None = None
    date: str | None = None
    scope: Literal["all","cs","cs_suspected"] | None = None
    regions: list[str] = []
    directions: list[str] = []
    types: list[Literal["campus","social","intern"]] = []
    skills: list[str] = []
    skill_match: Literal["all","any","resolved_all"] = "all"
    ai_level: Literal["明确要求","优先或加分","职责中使用","其他提及","待核实","有正文未提及","缺正文","其他"] | None = None
    tool: str | None = None
    mode: Literal["demand","match","gain"] = "demand"
    profile: Profile = Field(default_factory=Profile)
    plans: list[list[str]] = Field(default_factory=list,max_length=2)
    budget: Literal[1,2] = 2
    required: str | None = None
    candidates: list[str] | None = None
    include_scores: bool = False
    group: Literal["covered","basic","missing","pending","excluded","unlisted","gain","extra","joint","shared","left","right","other"] | None = None
    reference: str | None = None
    compare_cities: list[str] = Field(default_factory=list,max_length=2)
    level: Literal["province","city"] = "province"
    area: str | None = None
    page: int = Field(1,ge=1)
    size: int = Field(20,ge=1,le=200)


class RecommendationQuery(Query):
    size: int = Field(5,ge=1,le=200)

