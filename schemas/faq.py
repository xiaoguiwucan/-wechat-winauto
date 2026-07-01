"""
FAQ相关数据模式
"""
from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field, field_validator

from utils.datetime_utc import parse_query_datetime


class FAQBase(BaseModel):
    """FAQ基础信息"""
    question: str = Field(..., min_length=1, max_length=1000, description="问题")
    answer: str = Field(..., min_length=1, description="答案")
    category: Optional[str] = Field(None, max_length=50, description="分类")
    keywords: Optional[List[str]] = Field(default=[], description="关键词列表")
    priority: bool = Field(default=False, description="是否优先匹配")
    groups: Optional[List[str]] = Field(default=[], description="适用群组列表")


class FAQCreate(FAQBase):
    """创建FAQ"""
    pass


class FAQUpdate(BaseModel):
    """更新FAQ"""
    question: Optional[str] = Field(None, min_length=1, max_length=1000, description="问题")
    answer: Optional[str] = Field(None, min_length=1, description="答案")
    category: Optional[str] = Field(None, max_length=50, description="分类")
    keywords: Optional[List[str]] = Field(None, description="关键词列表")
    priority: Optional[bool] = Field(None, description="是否优先匹配")
    groups: Optional[List[str]] = Field(None, description="适用群组列表")
    status: Optional[str] = Field(None, description="状态")


class FAQInDB(FAQBase):
    """数据库中的FAQ信息"""
    id: int
    status: str = Field(..., description="状态")
    hit_count: int = Field(..., description="命中次数")
    created_at: str = Field(..., description="创建时间")
    updated_at: str = Field(..., description="更新时间")

    class Config:
        from_attributes = True


class FAQMatch(BaseModel):
    """FAQ匹配结果"""
    faq_id: int = Field(..., description="FAQ ID")
    question: str = Field(..., description="问题")
    answer: str = Field(..., description="答案")
    similarity: float = Field(..., description="相似度")
    match_type: str = Field(..., description="匹配类型")
    confidence: float = Field(..., description="置信度")


class FAQSearchRequest(BaseModel):
    """FAQ搜索请求"""
    query: str = Field(..., min_length=1, description="搜索查询")
    category: Optional[str] = Field(None, description="分类过滤")
    group_name: Optional[str] = Field(None, description="群组/私聊名称，用于过滤生效群组（单名，兼容旧逻辑）")
    group_names: Optional[List[str]] = Field(None, description="有效群组名列表，FAQ groups 与任一名有交集即生效")
    limit: int = Field(default=5, ge=1, le=20, description="返回结果数量")
    threshold: float = Field(default=0.6, ge=0.0, le=1.0, description="相似度阈值")


class FAQSearchResponse(BaseModel):
    """FAQ搜索响应"""
    query: str = Field(..., description="搜索查询")
    matches: List[FAQMatch] = Field(..., description="匹配结果")
    total_count: int = Field(..., description="总结果数")


class FAQCategoryBase(BaseModel):
    """FAQ分类基础信息"""
    name: str = Field(..., min_length=1, max_length=50, description="分类名称")
    description: Optional[str] = Field(None, description="分类描述")
    sort_order: int = Field(default=0, description="排序顺序")


class FAQCategoryCreate(FAQCategoryBase):
    """创建FAQ分类"""
    pass


class FAQCategoryUpdate(BaseModel):
    """更新FAQ分类"""
    name: Optional[str] = Field(None, min_length=1, max_length=50, description="分类名称")
    description: Optional[str] = Field(None, description="分类描述")
    sort_order: Optional[int] = Field(None, description="排序顺序")
    status: Optional[str] = Field(None, description="状态")


class FAQCategoryInDB(FAQCategoryBase):
    """数据库中的FAQ分类信息"""
    id: int
    status: str = Field(..., description="状态")
    faq_count: Optional[int] = Field(0, description="FAQ数量")
    created_at: str = Field(..., description="创建时间")
    updated_at: str = Field(..., description="更新时间")
    
    class Config:
        from_attributes = True


class FAQBatchImport(BaseModel):
    """批量导入FAQ"""
    faqs: List[FAQCreate] = Field(..., description="FAQ列表")
    overwrite: bool = Field(default=False, description="是否覆盖同名问题")


class FAQBatchImportResult(BaseModel):
    """批量导入结果"""
    total: int = Field(..., description="总数")
    success: int = Field(..., description="成功数")
    failed: int = Field(..., description="失败数")
    errors: List[str] = Field(default=[], description="错误信息")


class FAQAnalytics(BaseModel):
    """FAQ分析数据"""
    total_faqs: int = Field(..., description="FAQ总数")
    total_categories: int = Field(..., description="分类总数")
    avg_hit_rate: float = Field(..., description="平均命中率")
    top_faqs: List[FAQInDB] = Field(..., description="热门FAQ")
    category_stats: List[dict] = Field(..., description="分类统计")


class FAQTestRequest(BaseModel):
    """FAQ测试请求"""
    questions: List[str] = Field(..., description="测试问题列表")
    threshold: float = Field(default=0.6, description="相似度阈值")


class FAQTestResult(BaseModel):
    """FAQ测试结果"""
    question: str = Field(..., description="测试问题")
    best_match: Optional[FAQMatch] = Field(None, description="最佳匹配")
    all_matches: List[FAQMatch] = Field(..., description="所有匹配结果")
    is_matched: bool = Field(..., description="是否匹配成功")


class FAQExtractFromChatRequest(BaseModel):
    """从聊天记录抽取FAQ请求"""
    config_id: int = Field(..., description="微信配置ID")
    start_time: datetime = Field(..., description="开始时间")
    end_time: datetime = Field(..., description="结束时间")
    group_ids: Optional[List[str]] = Field(None, description="聊天配置ID列表，为空则不过滤群组")
    llm_config_id: Optional[int] = Field(None, description="大模型配置ID，为空则使用默认大模型")

    @field_validator("start_time", "end_time", mode="after")
    @classmethod
    def _extract_times_as_utc(cls, v: datetime) -> datetime:
        return parse_query_datetime(v) or v


class FAQExtractFromChatItem(BaseModel):
    """抽取出的单条FAQ"""
    question: str = Field(..., description="问题")
    answer: str = Field(..., description="答案")
    category: Optional[str] = Field(None, description="分类（若模型推断）")
    groups: Optional[List[str]] = Field(default=[], description="导入时生效群组")


class FAQExtractFromChatResponse(BaseModel):
    """从聊天记录抽取FAQ响应"""
    items: List[FAQExtractFromChatItem] = Field(..., description="抽取的FAQ列表")
    total: int = Field(..., description="总数")
    batches_processed: int = Field(..., description="处理的批次数")


class FAQExtractFromTextRequest(BaseModel):
    """从文本抽取FAQ请求"""
    text: str = Field(..., description="待抽取的文本内容")
    llm_config_id: Optional[int] = Field(None, description="大模型配置ID，为空则使用默认大模型")