"""
聊天配置管理工具类
包括规则引擎、成员分析、运营策略等核心功能
"""
import re
import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple, Union
from dataclasses import dataclass
from enum import Enum
import logging
from config.logging import get_logger

logger = get_logger(__name__)


class RuleMatchResult(Enum):
    """规则匹配结果"""
    MATCHED = "matched"
    NOT_MATCHED = "not_matched"
    ERROR = "error"


@dataclass
class RuleExecutionContext:
    """规则执行上下文"""
    group_id: int
    member_id: str
    message: Optional[str] = None
    event_type: Optional[str] = None
    timestamp: Optional[datetime] = None
    metadata: Optional[Dict[str, Any]] = None


@dataclass
class RuleExecutionResult:
    """规则执行结果"""
    rule_id: int
    matched: bool
    action_taken: bool
    action_result: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    execution_time: Optional[float] = None


class GroupRuleEngine:
    """群组规则引擎"""
    
    def __init__(self):
        self.logger = get_logger(f"{__name__}.RuleEngine")
    
    def evaluate_trigger(self, rule: Dict[str, Any], context: RuleExecutionContext) -> bool:
        """评估触发器条件"""
        try:
            trigger_type = rule.get("trigger_type")
            trigger_config = rule.get("trigger_config", {})
            
            if trigger_type == "message":
                return self._evaluate_message_trigger(trigger_config, context)
            elif trigger_type == "join":
                return context.event_type == "member_join"
            elif trigger_type == "leave":
                return context.event_type == "member_leave"
            elif trigger_type == "time":
                return self._evaluate_time_trigger(trigger_config, context)
            elif trigger_type == "keyword":
                return self._evaluate_keyword_trigger(trigger_config, context)
            elif trigger_type == "pattern":
                return self._evaluate_pattern_trigger(trigger_config, context)
            
            return False
            
        except Exception as e:
            self.logger.error(f"评估触发器失败: {e}")
            return False
    
    def _evaluate_message_trigger(self, config: Dict[str, Any], context: RuleExecutionContext) -> bool:
        """评估消息触发器"""
        if not context.message:
            return False
        
        message = context.message.lower()
        
        # 检查消息长度
        if "min_length" in config and len(context.message) < config["min_length"]:
            return False
        if "max_length" in config and len(context.message) > config["max_length"]:
            return False
        
        # 检查关键词
        if "keywords" in config:
            keywords = [kw.lower() for kw in config["keywords"]]
            if not any(keyword in message for keyword in keywords):
                return False
        
        # 检查排除关键词
        if "exclude_keywords" in config:
            exclude_keywords = [kw.lower() for kw in config["exclude_keywords"]]
            if any(keyword in message for keyword in exclude_keywords):
                return False
        
        return True
    
    def _evaluate_time_trigger(self, config: Dict[str, Any], context: RuleExecutionContext) -> bool:
        """评估时间触发器"""
        now = context.timestamp or datetime.now()
        
        # 检查工作时间
        if "work_hours" in config:
            start_hour = config["work_hours"].get("start", 0)
            end_hour = config["work_hours"].get("end", 24)
            current_hour = now.hour
            
            if not (start_hour <= current_hour < end_hour):
                return False
        
        # 检查工作日
        if "work_days" in config:
            work_days = config["work_days"]  # [1,2,3,4,5] for Mon-Fri
            current_day = now.weekday() + 1  # 1-7
            
            if current_day not in work_days:
                return False
        
        return True
    
    def _evaluate_keyword_trigger(self, config: Dict[str, Any], context: RuleExecutionContext) -> bool:
        """评估关键词触发器"""
        if not context.message:
            return False
        
        message = context.message.lower()
        keywords = [kw.lower() for kw in config.get("keywords", [])]
        match_type = config.get("match_type", "any")  # any, all, exact
        
        if match_type == "any":
            return any(keyword in message for keyword in keywords)
        elif match_type == "all":
            return all(keyword in message for keyword in keywords)
        elif match_type == "exact":
            return message.strip() in keywords
        
        return False
    
    def _evaluate_pattern_trigger(self, config: Dict[str, Any], context: RuleExecutionContext) -> bool:
        """评估正则模式触发器"""
        if not context.message:
            return False
        
        patterns = config.get("patterns", [])
        flags = config.get("flags", 0)
        
        for pattern in patterns:
            try:
                if re.search(pattern, context.message, flags):
                    return True
            except re.error as e:
                self.logger.error(f"正则表达式错误: {pattern}, {e}")
        
        return False
    
    def execute_action(self, rule: Dict[str, Any], context: RuleExecutionContext) -> Dict[str, Any]:
        """执行规则动作"""
        try:
            action = rule.get("action")
            action_config = rule.get("action_config", {})
            
            if action == "reply":
                return self._execute_reply_action(action_config, context)
            elif action == "mute":
                return self._execute_mute_action(action_config, context)
            elif action == "kick":
                return self._execute_kick_action(action_config, context)
            elif action == "warning":
                return self._execute_warning_action(action_config, context)
            elif action == "approve":
                return self._execute_approve_action(action_config, context)
            elif action == "reject":
                return self._execute_reject_action(action_config, context)
            
            return {"success": False, "error": f"未知动作类型: {action}"}
            
        except Exception as e:
            self.logger.error(f"执行动作失败: {e}")
            return {"success": False, "error": str(e)}
    
    def _execute_reply_action(self, config: Dict[str, Any], context: RuleExecutionContext) -> Dict[str, Any]:
        """执行回复动作"""
        message_template = config.get("message", "")
        
        # 替换变量
        variables = {
            "member_name": context.metadata.get("member_name", ""),
            "group_name": context.metadata.get("group_name", ""),
            "current_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "member_id": context.member_id
        }
        
        reply_message = message_template
        for key, value in variables.items():
            reply_message = reply_message.replace(f"{{{key}}}", str(value))
        
        return {
            "success": True,
            "action": "reply",
            "message": reply_message,
            "delay": config.get("delay", 0)
        }
    
    def _execute_mute_action(self, config: Dict[str, Any], context: RuleExecutionContext) -> Dict[str, Any]:
        """执行禁言动作"""
        duration = config.get("duration", 300)  # 默认5分钟
        reason = config.get("reason", "违反群规")
        
        return {
            "success": True,
            "action": "mute",
            "member_id": context.member_id,
            "duration": duration,
            "reason": reason
        }
    
    def _execute_kick_action(self, config: Dict[str, Any], context: RuleExecutionContext) -> Dict[str, Any]:
        """执行踢出动作"""
        reason = config.get("reason", "违反群规")
        
        return {
            "success": True,
            "action": "kick",
            "member_id": context.member_id,
            "reason": reason
        }
    
    def _execute_warning_action(self, config: Dict[str, Any], context: RuleExecutionContext) -> Dict[str, Any]:
        """执行警告动作"""
        warning_message = config.get("message", "请注意遵守群规")
        escalate_after = config.get("escalate_after", 3)
        
        return {
            "success": True,
            "action": "warning",
            "member_id": context.member_id,
            "message": warning_message,
            "escalate_after": escalate_after
        }
    
    def _execute_approve_action(self, config: Dict[str, Any], context: RuleExecutionContext) -> Dict[str, Any]:
        """执行批准动作"""
        return {
            "success": True,
            "action": "approve",
            "member_id": context.member_id
        }
    
    def _execute_reject_action(self, config: Dict[str, Any], context: RuleExecutionContext) -> Dict[str, Any]:
        """执行拒绝动作"""
        reason = config.get("reason", "不符合群组要求")
        
        return {
            "success": True,
            "action": "reject",
            "member_id": context.member_id,
            "reason": reason
        }


class GroupMemberAnalyzer:
    """群组成员分析器"""
    
    def __init__(self):
        self.logger = get_logger(f"{__name__}.MemberAnalyzer")
    
    def analyze_member_activity(self, member_data: Dict[str, Any]) -> Dict[str, Any]:
        """分析成员活跃度"""
        try:
            messages = member_data.get("messages", [])
            join_time = member_data.get("join_time")
            
            if not messages:
                return self._get_inactive_analysis(join_time)
            
            # 计算活跃度指标
            total_messages = len(messages)
            days_in_group = self._calculate_days_in_group(join_time)
            avg_daily_messages = total_messages / max(days_in_group, 1)
            
            # 分析消息时间分布
            time_distribution = self._analyze_time_distribution(messages)
            
            # 分析活跃度趋势
            activity_trend = self._analyze_activity_trend(messages)
            
            # 计算参与度评分
            engagement_score = self._calculate_engagement_score(
                avg_daily_messages, time_distribution, activity_trend
            )
            
            return {
                "total_messages": total_messages,
                "days_in_group": days_in_group,
                "avg_daily_messages": round(avg_daily_messages, 2),
                "time_distribution": time_distribution,
                "activity_trend": activity_trend,
                "engagement_score": engagement_score,
                "activity_level": self._get_activity_level(engagement_score)
            }
            
        except Exception as e:
            self.logger.error(f"分析成员活跃度失败: {e}")
            return {"error": str(e)}
    
    def _get_inactive_analysis(self, join_time: Optional[datetime]) -> Dict[str, Any]:
        """获取非活跃成员分析"""
        days_in_group = self._calculate_days_in_group(join_time) if join_time else 0
        
        return {
            "total_messages": 0,
            "days_in_group": days_in_group,
            "avg_daily_messages": 0,
            "time_distribution": {},
            "activity_trend": "inactive",
            "engagement_score": 0,
            "activity_level": "inactive"
        }
    
    def _calculate_days_in_group(self, join_time: Optional[datetime]) -> int:
        """计算在群天数"""
        if not join_time:
            return 0
        
        return (datetime.now() - join_time).days + 1
    
    def _analyze_time_distribution(self, messages: List[Dict[str, Any]]) -> Dict[str, int]:
        """分析消息时间分布"""
        distribution = {str(i): 0 for i in range(24)}
        
        for message in messages:
            timestamp = message.get("timestamp")
            if timestamp:
                hour = timestamp.hour
                distribution[str(hour)] += 1
        
        return distribution
    
    def _analyze_activity_trend(self, messages: List[Dict[str, Any]]) -> str:
        """分析活跃度趋势"""
        if len(messages) < 7:
            return "insufficient_data"
        
        # 按天统计消息数量
        daily_counts = {}
        for message in messages:
            timestamp = message.get("timestamp")
            if timestamp:
                date_key = timestamp.date().isoformat()
                daily_counts[date_key] = daily_counts.get(date_key, 0) + 1
        
        # 计算趋势
        if len(daily_counts) < 3:
            return "stable"
        
        recent_avg = sum(list(daily_counts.values())[-3:]) / 3
        early_avg = sum(list(daily_counts.values())[:3]) / 3
        
        if recent_avg > early_avg * 1.2:
            return "increasing"
        elif recent_avg < early_avg * 0.8:
            return "decreasing"
        else:
            return "stable"
    
    def _calculate_engagement_score(self, avg_daily_messages: float, 
                                  time_distribution: Dict[str, int], 
                                  activity_trend: str) -> float:
        """计算参与度评分"""
        score = 0.0
        
        # 基于平均日消息数 (0-40分)
        message_score = min(avg_daily_messages * 2, 40)
        score += message_score
        
        # 基于时间分布多样性 (0-30分)
        active_hours = sum(1 for count in time_distribution.values() if count > 0)
        diversity_score = min(active_hours * 1.25, 30)
        score += diversity_score
        
        # 基于活跃度趋势 (0-30分)
        trend_scores = {
            "increasing": 30,
            "stable": 20,
            "decreasing": 10,
            "inactive": 0,
            "insufficient_data": 15
        }
        score += trend_scores.get(activity_trend, 0)
        
        return min(score, 100)
    
    def _get_activity_level(self, engagement_score: float) -> str:
        """获取活跃度等级"""
        if engagement_score >= 80:
            return "very_active"
        elif engagement_score >= 60:
            return "active"
        elif engagement_score >= 40:
            return "moderate"
        elif engagement_score >= 20:
            return "low"
        else:
            return "inactive"
    
    def identify_influential_members(self, members_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """识别影响力成员"""
        try:
            influential_members = []
            
            for member in members_data:
                influence_score = self._calculate_influence_score(member)
                
                if influence_score >= 70:
                    influential_members.append({
                        "member_id": member.get("member_id"),
                        "member_name": member.get("member_name"),
                        "influence_score": influence_score,
                        "influence_factors": self._get_influence_factors(member)
                    })
            
            # 按影响力评分排序
            influential_members.sort(key=lambda x: x["influence_score"], reverse=True)
            
            return influential_members
            
        except Exception as e:
            self.logger.error(f"识别影响力成员失败: {e}")
            return []
    
    def _calculate_influence_score(self, member: Dict[str, Any]) -> float:
        """计算成员影响力评分"""
        score = 0.0
        
        # 消息数量权重 (0-25分)
        message_count = member.get("message_count", 0)
        message_score = min(message_count / 10, 25)
        score += message_score
        
        # 回复频率权重 (0-25分)
        replies_received = member.get("replies_received", 0)
        reply_score = min(replies_received / 5, 25)
        score += reply_score
        
        # 在群时长权重 (0-20分)
        join_time = member.get("join_time")
        if join_time:
            days_in_group = self._calculate_days_in_group(join_time)
            tenure_score = min(days_in_group / 30 * 20, 20)
            score += tenure_score
        
        # 角色权重 (0-15分)
        role_scores = {"owner": 15, "admin": 12, "member": 8, "guest": 5}
        role = member.get("role", "member")
        score += role_scores.get(role, 5)
        
        # 活跃度权重 (0-15分)
        activity_analysis = self.analyze_member_activity(member)
        engagement_score = activity_analysis.get("engagement_score", 0)
        activity_weight = (engagement_score / 100) * 15
        score += activity_weight
        
        return min(score, 100)
    
    def _get_influence_factors(self, member: Dict[str, Any]) -> List[str]:
        """获取影响力因素"""
        factors = []
        
        if member.get("message_count", 0) > 100:
            factors.append("high_message_volume")
        
        if member.get("replies_received", 0) > 50:
            factors.append("high_interaction")
        
        if member.get("role") in ["owner", "admin"]:
            factors.append("leadership_role")
        
        join_time = member.get("join_time")
        if join_time and self._calculate_days_in_group(join_time) > 90:
            factors.append("long_tenure")
        
        activity_analysis = self.analyze_member_activity(member)
        if activity_analysis.get("engagement_score", 0) > 80:
            factors.append("high_engagement")
        
        return factors


class GroupOperationStrategy:
    """群组运营策略执行器"""
    
    def __init__(self):
        self.logger = get_logger(f"{__name__}.OperationStrategy")
    
    def execute_engagement_strategy(self, group_id: int, config: Dict[str, Any]) -> Dict[str, Any]:
        """执行参与度提升策略"""
        try:
            strategy_type = config.get("type", "daily_question")
            
            if strategy_type == "daily_question":
                return self._execute_daily_question_strategy(group_id, config)
            elif strategy_type == "topic_discussion":
                return self._execute_topic_discussion_strategy(group_id, config)
            elif strategy_type == "member_highlight":
                return self._execute_member_highlight_strategy(group_id, config)
            
            return {"success": False, "error": f"未知策略类型: {strategy_type}"}
            
        except Exception as e:
            self.logger.error(f"执行参与度策略失败: {e}")
            return {"success": False, "error": str(e)}
    
    def _execute_daily_question_strategy(self, group_id: int, config: Dict[str, Any]) -> Dict[str, Any]:
        """执行每日问题策略"""
        questions = config.get("questions", [])
        if not questions:
            return {"success": False, "error": "问题列表为空"}
        
        # 选择问题（可以是随机或轮询）
        import random
        question = random.choice(questions)
        
        return {
            "success": True,
            "action": "send_message",
            "message": f"💬 每日话题：{question}",
            "strategy": "daily_question"
        }
    
    def _execute_topic_discussion_strategy(self, group_id: int, config: Dict[str, Any]) -> Dict[str, Any]:
        """执行话题讨论策略"""
        topics = config.get("topics", [])
        if not topics:
            return {"success": False, "error": "话题列表为空"}
        
        import random
        topic = random.choice(topics)
        
        message = f"🔥 热门话题讨论：{topic['title']}\n\n{topic.get('description', '')}"
        
        return {
            "success": True,
            "action": "send_message",
            "message": message,
            "strategy": "topic_discussion"
        }
    
    def _execute_member_highlight_strategy(self, group_id: int, config: Dict[str, Any]) -> Dict[str, Any]:
        """执行成员亮点策略"""
        # 这里需要从数据库获取活跃成员信息
        # 暂时返回模拟结果
        
        return {
            "success": True,
            "action": "send_message",
            "message": "⭐ 本周活跃成员表彰即将发布...",
            "strategy": "member_highlight"
        }
    
    def execute_content_promotion_strategy(self, group_id: int, config: Dict[str, Any]) -> Dict[str, Any]:
        """执行内容推广策略"""
        try:
            promotion_type = config.get("type", "product_showcase")
            
            if promotion_type == "product_showcase":
                return self._execute_product_showcase(group_id, config)
            elif promotion_type == "faq_highlight":
                return self._execute_faq_highlight(group_id, config)
            elif promotion_type == "tips_sharing":
                return self._execute_tips_sharing(group_id, config)
            
            return {"success": False, "error": f"未知推广类型: {promotion_type}"}
            
        except Exception as e:
            self.logger.error(f"执行内容推广策略失败: {e}")
            return {"success": False, "error": str(e)}
    
    def _execute_product_showcase(self, group_id: int, config: Dict[str, Any]) -> Dict[str, Any]:
        """执行产品展示"""
        products = config.get("products", [])
        if not products:
            return {"success": False, "error": "产品列表为空"}
        
        import random
        product = random.choice(products)
        
        message = f"🛍️ 产品推荐：{product['name']}\n\n{product.get('description', '')}\n💰 价格：{product.get('price', 'N/A')}"
        
        return {
            "success": True,
            "action": "send_message",
            "message": message,
            "strategy": "product_showcase"
        }
    
    def _execute_faq_highlight(self, group_id: int, config: Dict[str, Any]) -> Dict[str, Any]:
        """执行FAQ亮点"""
        faqs = config.get("faqs", [])
        if not faqs:
            return {"success": False, "error": "FAQ列表为空"}
        
        import random
        faq = random.choice(faqs)
        
        message = f"❓ 常见问题：{faq['question']}\n\n✅ 答案：{faq['answer']}"
        
        return {
            "success": True,
            "action": "send_message",
            "message": message,
            "strategy": "faq_highlight"
        }
    
    def _execute_tips_sharing(self, group_id: int, config: Dict[str, Any]) -> Dict[str, Any]:
        """执行技巧分享"""
        tips = config.get("tips", [])
        if not tips:
            return {"success": False, "error": "技巧列表为空"}
        
        import random
        tip = random.choice(tips)
        
        message = f"💡 实用技巧：{tip}"
        
        return {
            "success": True,
            "action": "send_message",
            "message": message,
            "strategy": "tips_sharing"
        }


# 全局实例
group_rule_engine = GroupRuleEngine()
group_member_analyzer = GroupMemberAnalyzer()
group_operation_strategy = GroupOperationStrategy()


class GroupConfigManager:
    """群组配置管理器"""
    
    def __init__(self):
        self.logger = get_logger(f"{__name__}.ConfigManager")
        self._default_configs = self._load_default_configs()
    
    def _load_default_configs(self) -> Dict[str, Dict[str, Any]]:
        """加载默认配置"""
        return {
            "wechat": {
                "welcome_message": "欢迎加入微信群！",
                "auto_reply_enabled": True,
                "keyword_detection_enabled": True,
                "faq_enabled": True,
                "llm_enabled": True,
                "moderation_enabled": False,
                "work_time_start": "09:00",
                "work_time_end": "18:00",
                "timezone": "Asia/Shanghai",
                "max_members": 500
            },
            "qq": {
                "welcome_message": "欢迎加入QQ群！",
                "auto_reply_enabled": True,
                "keyword_detection_enabled": True,
                "faq_enabled": True,
                "llm_enabled": True,
                "moderation_enabled": False,
                "work_time_start": "09:00",
                "work_time_end": "18:00",
                "timezone": "Asia/Shanghai",
                "max_members": 2000
            },
            "telegram": {
                "welcome_message": "Welcome to Telegram group!",
                "auto_reply_enabled": True,
                "keyword_detection_enabled": True,
                "faq_enabled": True,
                "llm_enabled": True,
                "moderation_enabled": True,
                "work_time_start": "09:00",
                "work_time_end": "18:00",
                "timezone": "UTC",
                "max_members": 200000
            }
        }
    
    def get_default_config(self, group_type: str) -> Dict[str, Any]:
        """获取默认配置"""
        return self._default_configs.get(group_type, self._default_configs["wechat"])
    
    def validate_config(self, config: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """验证配置"""
        errors = []
        
        # 验证工作时间格式
        if "work_time_start" in config:
            if not self._validate_time_format(config["work_time_start"]):
                errors.append("工作时间开始格式错误，应为 HH:MM")
        
        if "work_time_end" in config:
            if not self._validate_time_format(config["work_time_end"]):
                errors.append("工作时间结束格式错误，应为 HH:MM")
        
        # 验证成员数量限制
        if "max_members" in config:
            max_members = config["max_members"]
            if not isinstance(max_members, int) or max_members <= 0:
                errors.append("最大成员数必须为正整数")
        
        return len(errors) == 0, errors
    
    def _validate_time_format(self, time_str: str) -> bool:
        """验证时间格式"""
        try:
            parts = time_str.split(":")
            if len(parts) != 2:
                return False
            
            hour, minute = int(parts[0]), int(parts[1])
            return 0 <= hour <= 23 and 0 <= minute <= 59
        except (ValueError, AttributeError):
            return False
    
    def merge_configs(self, base_config: Dict[str, Any], update_config: Dict[str, Any]) -> Dict[str, Any]:
        """合并配置"""
        merged = base_config.copy()
        merged.update(update_config)
        return merged


# 全局配置管理器实例
group_config_manager = GroupConfigManager()