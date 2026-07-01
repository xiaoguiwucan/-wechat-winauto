"""
关键词相关数据模式
"""
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from enum import Enum


class MatchType(str, Enum):
    """匹配类型"""
    EXACT = "exact"          # 精确匹配
    CONTAINS = "contains"    # 包含匹配
    STARTS_WITH = "starts_with"  # 开头匹配
    ENDS_WITH = "ends_with"  # 结尾匹配
    REGEX = "regex"          # 正则匹配


class ReplyType(str, Enum):
    """回复类型"""
    TEXT = "text"            # 文本回复
    IMAGE = "image"          # 图片回复
    LINK = "link"            # 链接回复
    TEMPLATE = "template"    # 模板回复
    COMBINED = "combined"    # 组合消息
    ACTION = "action"        # 执行操作


class CombinedMessage(BaseModel):
    """组合消息中的单个消息"""
    type: str = Field(..., description="消息类型(text/image)")
    content: str = Field(..., description="消息内容")


class KeywordBase(BaseModel):
    """关键词基础信息"""
    keyword: str = Field(..., min_length=1, max_length=100, description="关键词")
    match_type: MatchType = Field(default=MatchType.CONTAINS, description="匹配类型")
    reply_type: ReplyType = Field(default=ReplyType.TEXT, description="回复类型")
    reply_content: str = Field(..., description="回复内容")
    priority: int = Field(default=0, description="优先级(数字越大优先级越高)")
    is_case_sensitive: bool = Field(default=False, description="是否区分大小写")
    enabled: bool = Field(default=True, description="是否启用")
    groups: Optional[List[str]] = Field(default=[], description="适用群组列表")
    tags: Optional[List[str]] = Field(default=[], description="标签列表")


class KeywordCreate(KeywordBase):
    """创建关键词"""
    pass


class KeywordUpdate(BaseModel):
    """更新关键词"""
    keyword: Optional[str] = Field(None, min_length=1, max_length=100, description="关键词")
    match_type: Optional[MatchType] = Field(None, description="匹配类型")
    reply_type: Optional[ReplyType] = Field(None, description="回复类型")
    reply_content: Optional[str] = Field(None, description="回复内容")
    priority: Optional[int] = Field(None, description="优先级")
    is_case_sensitive: Optional[bool] = Field(None, description="是否区分大小写")
    enabled: Optional[bool] = Field(None, description="是否启用")
    groups: Optional[List[str]] = Field(None, description="适用群组列表")
    tags: Optional[List[str]] = Field(None, description="标签列表")
    status: Optional[str] = Field(None, description="状态")


class KeywordInDB(KeywordBase):
    """数据库中的关键词信息"""
    id: int
    status: str = Field(..., description="状态")
    hit_count: int = Field(..., description="命中次数")
    last_hit_time: Optional[str] = Field(None, description="最后命中时间")
    created_at: str = Field(..., description="创建时间")
    updated_at: str = Field(..., description="更新时间")
    
    class Config:
        from_attributes = True


class KeywordMatch(BaseModel):
    """关键词匹配结果"""
    keyword_id: int = Field(..., description="关键词ID")
    keyword: str = Field(..., description="关键词")
    match_type: str = Field(..., description="匹配类型")
    reply_type: str = Field(..., description="回复类型")
    reply_content: str = Field(..., description="回复内容")
    priority: int = Field(..., description="优先级")
    matched_text: str = Field(..., description="匹配的文本")
    confidence: float = Field(..., description="匹配置信度")


class KeywordSearchRequest(BaseModel):
    """关键词搜索请求"""
    text: str = Field(..., min_length=1, description="要匹配的文本")
    group_name: Optional[str] = Field(None, description="群组/私聊名称（单名，兼容旧逻辑）")
    group_names: Optional[List[str]] = Field(None, description="有效群组名列表，规则 groups 与任一名有交集即通过")
    limit: int = Field(default=5, ge=1, le=20, description="返回结果数量")
    enabled_only: bool = Field(default=True, description="只返回启用的关键词")


class KeywordSearchResponse(BaseModel):
    """关键词搜索响应"""
    text: str = Field(..., description="搜索文本")
    matches: List[KeywordMatch] = Field(..., description="匹配结果")
    total_count: int = Field(..., description="总结果数")
    best_match: Optional[KeywordMatch] = Field(None, description="最佳匹配")


class KeywordBatchRequest(BaseModel):
    """批量关键词操作请求"""
    keywords: List[KeywordCreate] = Field(..., description="关键词列表")
    overwrite: bool = Field(default=False, description="是否覆盖同名关键词")


class KeywordBatchResult(BaseModel):
    """批量操作结果"""
    total: int = Field(..., description="总数")
    success: int = Field(..., description="成功数")
    failed: int = Field(..., description="失败数")
    errors: List[str] = Field(default=[], description="错误信息")
    created_ids: List[int] = Field(default=[], description="创建的关键词ID")


class KeywordStats(BaseModel):
    """关键词统计"""
    total_keywords: int = Field(..., description="关键词总数")
    enabled_keywords: int = Field(..., description="启用的关键词数")
    total_hits: int = Field(..., description="总命中次数")
    avg_hit_rate: float = Field(..., description="平均命中率")
    top_keywords: List[KeywordInDB] = Field(..., description="热门关键词")
    match_type_stats: Dict[str, int] = Field(..., description="匹配类型统计")
    reply_type_stats: Dict[str, int] = Field(..., description="回复类型统计")


class KeywordTestRequest(BaseModel):
    """关键词测试请求"""
    test_texts: List[str] = Field(..., description="测试文本列表")
    group_name: Optional[str] = Field(None, description="测试群组")
    test_all: bool = Field(default=False, description="是否测试所有关键词")


class KeywordTestResult(BaseModel):
    """关键词测试结果"""
    text: str = Field(..., description="测试文本")
    matches: List[KeywordMatch] = Field(..., description="匹配的关键词")
    best_match: Optional[KeywordMatch] = Field(None, description="最佳匹配")
    match_count: int = Field(..., description="匹配数量")
    has_match: bool = Field(..., description="是否有匹配")


class KeywordImportTemplate(BaseModel):
    """关键词导入模板"""
    keyword: str = Field(..., description="关键词")
    match_type: str = Field(default="contains", description="匹配类型")
    reply_content: str = Field(..., description="回复内容")
    priority: int = Field(default=0, description="优先级")
    enabled: bool = Field(default=True, description="是否启用")
    groups: str = Field(default="", description="适用群组(逗号分隔)")
    tags: str = Field(default="", description="标签(逗号分隔)")


class KeywordTemplate(BaseModel):
    """关键词模板"""
    name: str = Field(..., description="模板名称")
    description: Optional[str] = Field(None, description="模板描述")
    keywords: List[KeywordCreate] = Field(..., description="关键词列表")
    category: Optional[str] = Field(None, description="模板分类")


class KeywordRuleConfig(BaseModel):
    """关键词规则配置"""
    global_enabled: bool = Field(default=True, description="全局启用状态")
    max_matches: int = Field(default=5, description="最大匹配数量")
    priority_threshold: int = Field(default=0, description="优先级阈值")
    case_sensitive_default: bool = Field(default=False, description="默认区分大小写")
    auto_increment_hit: bool = Field(default=True, description="自动增加命中次数")
    response_delay: int = Field(default=0, description="响应延迟(秒)")


class KeywordAnalytics(BaseModel):
    """关键词分析"""
    date_range: str = Field(..., description="日期范围")
    total_matches: int = Field(..., description="总匹配次数")
    daily_matches: Dict[str, int] = Field(..., description="每日匹配次数")
    keyword_performance: List[Dict[str, Any]] = Field(..., description="关键词性能")
    match_type_distribution: Dict[str, int] = Field(..., description="匹配类型分布")
    group_statistics: Dict[str, int] = Field(..., description="群组统计")


class KeywordExportRequest(BaseModel):
    """关键词导出请求"""
    format: str = Field(default="json", description="导出格式(json/csv/excel)")
    filters: Optional[Dict[str, Any]] = Field(None, description="过滤条件")
    include_stats: bool = Field(default=False, description="是否包含统计信息")


class KeywordSuggestion(BaseModel):
    """关键词建议"""
    keyword: str = Field(..., description="建议的关键词")
    confidence: float = Field(..., description="置信度")
    source: str = Field(..., description="建议来源")
    frequency: int = Field(..., description="出现频率")
    related_keywords: List[str] = Field(default=[], description="相关关键词")


class KeywordExcelImportRequest(BaseModel):
    """Excel导入请求"""
    overwrite: bool = Field(default=False, description="是否覆盖同名关键词")
    skip_errors: bool = Field(default=True, description="是否跳过错误行继续导入")


class KeywordExcelImportResult(BaseModel):
    """Excel导入结果"""
    total: int = Field(..., description="总行数")
    success: int = Field(..., description="成功导入数")
    failed: int = Field(..., description="失败数")
    skipped: int = Field(..., description="跳过的行数")
    errors: List[str] = Field(default=[], description="错误信息")
    created_ids: List[int] = Field(default=[], description="创建的关键词ID")
    updated_ids: List[int] = Field(default=[], description="更新的关键词ID")