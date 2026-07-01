"""
打卡签到服务 - 处理打卡签到相关业务
"""
import json
import re
import random
import threading
from datetime import datetime, date, timedelta
from typing import Dict, Any, Optional, List, Tuple
from sqlalchemy.orm import Session

from schemas.wechat import MessageSend, MessageType
from schemas.order import CustomerCreate
from services.order_service import OrderService
from models.order import Customer
from config.logging import api_logger


class CheckInService:
    """打卡签到服务类"""
    
    # 类级别的内存数据，用于存储客户打卡信息
    # 格式: {customer_id: {"name": str, "wechat_id": Optional[str], "group_stats": Dict}}
    # group_stats格式: {group_name: {"last_date": str, "last_timestamp": str, "total_count": int, "continuous_count": int, "name": Optional[str]}}
    _customer_data: Dict[int, Dict[str, Any]] = {}
    _data_lock = threading.Lock()  # 线程安全锁
    
    # 排行榜数据，按群组分组
    # 格式: {group_name: {"continuous_leaderboard": List, "total_leaderboard": List}}
    _leaderboards: Dict[str, Dict[str, List[Tuple[int, str, int]]]] = {}
    _leaderboard_lock = threading.Lock()  # 排行榜锁
    
    # 缺省的心情描述词
    DEFAULT_MOODS = [
        "开心", "快乐", "愉悦", "兴奋", "满足", "幸福", "轻松", "愉快",
        "充满活力", "精神饱满", "心情舒畅", "神清气爽", "意气风发",
        "斗志昂扬", "满怀期待", "充满希望", "积极向上", "阳光明媚"
    ]
    
    # 缺省的签到语
    DEFAULT_CHECKIN_PHRASES = [
        "人生如逆旅", "我亦是行人", "路漫漫其修远兮", "吾将上下而求索",
        "今日事今日毕", "明日复明日", "明日何其多", "我生待明日",
        "万事成蹉跎", "一寸光阴一寸金", "寸金难买寸光阴", "少壮不努力",
        "老大徒伤悲", "书山有路勤为径", "学海无涯苦作舟", "宝剑锋从磨砺出",
        "梅花香自苦寒来", "不经一番寒彻骨", "怎得梅花扑鼻香", "长风破浪会有时",
        "直挂云帆济沧海", "会当凌绝顶", "一览众山小", "山重水复疑无路",
        "柳暗花明又一村", "沉舟侧畔千帆过", "病树前头万木春", "海阔凭鱼跃",
        "天高任鸟飞", "有志者事竟成", "不积跬步", "无以至千里",
        "不积小流", "无以成江海", "锲而不舍", "金石可镂",
        "绳锯木断", "水滴石穿", "精诚所至", "金石为开",
        "千里之行", "始于足下", "工欲善其事", "必先利其器",
        "己所不欲", "勿施于人", "三人行", "必有我师焉",
        "学而时习之", "不亦说乎", "温故而知新", "可以为师矣",
        "学而不思则罔", "思而不学则殆", "知之为知之", "不知为不知",
        "见贤思齐焉", "敏而好学", "不耻下问", "学而不厌",
        "诲人不倦", "逝者如斯夫", "不舍昼夜", "三军可夺帅也",
        "匹夫不可夺志也", "君子坦荡荡", "小人长戚戚", "君子和而不同",
        "人无远虑", "必有近忧", "君子求诸己", "小人求诸人",
        "小不忍", "则乱大谋", "过而不改", "是谓过矣",
        "朝闻道", "夕死可矣", "君子怀德", "小人怀土",
        "不患无位", "患所以立", "君子喻于义", "小人喻于利",
        "德不孤", "必有邻", "君子欲讷于言而敏于行"
    ]
    
    def __init__(self, db: Session):
        try:
            self.db = db
            api_logger.info("[CheckInService] 开始初始化CheckInService...")
            self.order_service = OrderService(db)
            api_logger.info("[CheckInService] OrderService创建成功")
            # 初始化时加载数据
            self._load_checkin_data()
            api_logger.info("[CheckInService] CheckInService初始化完成")
        except Exception as e:
            import traceback
            error_traceback = traceback.format_exc()
            api_logger.error(f"[CheckInService] 初始化失败: {str(e)}")
            api_logger.error(f"[CheckInService] 初始化异常堆栈:\n{error_traceback}")
            raise
    
    def handleCommand(
        self,
        context: Dict[str, Any],
        checkin_command: str = "打卡/签到",
        continuous_leaderboard_command: str = "连续签到榜",
        total_leaderboard_command: str = "累计签到榜",
        moods: Optional[List[str]] = None,
        checkin_phrases: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        处理打卡签到命令
        
        Args:
            context: 包含聊天信息的Dict，包含以下key：
                'user_id', 'group_id', 'group_name', 'message_content', 
                'keyword', 'message_timestamp', 'message_type', 'sender_id', 
                'sender_name', 'chat_type', 'direction'
            checkin_command: 打卡签到命令名，缺省为"打卡/签到"，可以用/分割指定多个
            continuous_leaderboard_command: 连续签到榜命令名，缺省为"连续签到榜"
            total_leaderboard_command: 累计签到榜命令名，缺省为"累计签到榜"
            moods: 今日心情数组，缺省使用内置的心情描述词
            checkin_phrases: 签到语数组，缺省使用内置的签到语
        
        Returns:
            处理结果Dict
        """
        try:
            message_content = context.get('message_content', '').strip()
            group_name = context.get('group_name', '')
            sender_name = context.get('sender_name', '')
            sender_id = context.get('sender_id') or context.get('user_id', '')
            
            if not message_content:
                return {
                    "success": False,
                    "message": "消息内容为空"
                }
            
            if not group_name:
                return {
                    "success": False,
                    "message": "缺少群组/私聊名称"
                }
            
            # 使用缺省值
            if moods is None:
                moods = self.DEFAULT_MOODS
            if checkin_phrases is None:
                checkin_phrases = self.DEFAULT_CHECKIN_PHRASES
            
            api_logger.info(f"[CheckInService] 处理命令 - 群组: {group_name}, 用户: {sender_name}, 消息: {message_content}")
            
            # 检查是否是连续签到榜命令（精确匹配）
            if message_content == continuous_leaderboard_command:
                return self._handle_continuous_leaderboard(group_name)
            
            # 检查是否是累计签到榜命令（精确匹配）
            if message_content == total_leaderboard_command:
                return self._handle_total_leaderboard(group_name)

            # 检查是否是打卡/签到命令（精确匹配）
            checkin_commands = [cmd.strip() for cmd in checkin_command.split('/')]
            if message_content in checkin_commands:
                return self._handle_checkin(group_name, sender_name, sender_id, moods, checkin_phrases)
            
            
            
            # 没有匹配到命令
            return {
                "success": False,
                "message": "未识别的命令"
            }
            
        except Exception as e:
            api_logger.error(f"[CheckInService] handleCommand 异常: {str(e)}")
            import traceback
            api_logger.error(f"[CheckInService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"处理失败: {str(e)}"
            }
    
    def _calculate_hours_until_tomorrow(self) -> int:
        """
        计算当前时间距离明天的小时数
        
        Returns:
            距离明天的小时数
        """
        now = datetime.now()
        tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        delta = tomorrow - now
        hours = int(delta.total_seconds() / 3600)
        return hours
    
    def _update_continuous_count(self, last_date_str: Optional[str], today: date, current_continuous: int = 0) -> int:
        """
        根据上次打卡时间更新连续打卡次数
        
        Args:
            last_date_str: 上次打卡日期字符串（ISO格式）
            today: 今天的日期
            current_continuous: 当前的连续打卡次数（用于连续打卡时+1）
        
        Returns:
            更新后的连续打卡次数
        """
        if not last_date_str:
            return 1  # 首次打卡
        
        try:
            last_date = date.fromisoformat(last_date_str)
            yesterday = today - timedelta(days=1)
            
            if last_date == yesterday:
                # 昨天打卡了，连续+1
                return current_continuous + 1
            elif last_date == today:
                # 今天已打卡（不应该到这里，但做保护）
                return current_continuous
            else:
                # 不是昨天，重置为1
                return 1
        except (ValueError, TypeError):
            return 1
    
    def _get_display_name(self, customer_id: int) -> str:
        """
        获取客户的显示名称（优先使用微信号，为空则使用客户名）
        
        Args:
            customer_id: 客户ID
        
        Returns:
            显示名称（微信号或客户名）
        """
        customer_data = self._customer_data.get(customer_id)
        if not customer_data:
            return "未知用户"
        
        wechat_id = customer_data.get("wechat_id")
        name = customer_data.get("name", "未知用户")
        
        # 优先使用微信号，如果微信号存在且不为空，则返回微信号，否则返回客户名
        if wechat_id and wechat_id.strip():
            return wechat_id.strip()
        return name
    
    def _load_checkin_data(self):
        """从数据库加载打卡数据到内存，使用新格式（按群组分组，只保存最后一次打卡记录和统计信息）"""
        try:
            api_logger.info("[CheckInService] 开始加载打卡数据...")
            with self._data_lock:
                self._customer_data.clear()
                
                # 查询所有客户
                api_logger.info("[CheckInService] 查询数据库中的客户数据...")
                customers = self.db.query(Customer).all()
                api_logger.info(f"[CheckInService] 从数据库加载打卡数据，共 {len(customers)} 个客户")
                
                today = date.today()
                today_str = today.isoformat()
                
                for idx, customer in enumerate(customers, 1):
                    if not customer.name:
                        continue
                    
                    api_logger.info(f"[CheckInService] 处理客户 {idx}/{len(customers)}: {customer.name}")
                    
                    # 解析 notes 字段
                    group_stats = {}
                    
                    if customer.notes:
                        try:
                            notes_data = json.loads(customer.notes)
                            checkins_data = notes_data.get("checkins", {})
                            
                            # 检查是否是旧格式（数组格式）
                            if isinstance(checkins_data, list):
                                # 旧格式：清空数据
                                api_logger.info(f"[CheckInService] 检测到客户 {customer.name} 使用旧格式数据，清空旧数据")
                                customer.notes = json.dumps({"checkins": {}}, ensure_ascii=False)
                                self.db.commit()
                            elif isinstance(checkins_data, dict):
                                # 新格式：按群组读取数据
                                for group_name, group_data in checkins_data.items():
                                    if not isinstance(group_data, dict):
                                        continue
                                    
                                    last_date = group_data.get("last_date", "")
                                    last_timestamp = group_data.get("last_timestamp", "")
                                    total_count = group_data.get("total_count", 0)
                                    continuous_count = group_data.get("continuous_count", 0)
                                    group_name_value = group_data.get("name")  # 读取群组级别的name字段
                                    
                                    group_stats[group_name] = {
                                        "last_date": last_date,
                                        "last_timestamp": last_timestamp,
                                        "total_count": total_count,
                                        "continuous_count": continuous_count,
                                        "today_checked": (last_date == today_str),
                                        "name": group_name_value  # 保存群组级别的name字段
                                    }
                                    
                                    api_logger.info(f"[CheckInService] 客户 {customer.name} 在群组 {group_name}: 累计{total_count}次, 连续{continuous_count}天, 最后打卡{last_date}")
                        except (json.JSONDecodeError, AttributeError, TypeError) as e:
                            api_logger.warning(f"[CheckInService] 客户 {customer.name} 的notes字段解析失败: {str(e)}")
                            # 解析失败，清空数据
                            customer.notes = json.dumps({"checkins": {}}, ensure_ascii=False)
                            self.db.commit()
                    
                    # 存储客户数据
                    self._customer_data[customer.id] = {
                        "name": customer.name,
                        "wechat_id": customer.wechat_id,
                        "group_stats": group_stats
                    }
                    api_logger.info(f"[CheckInService] 客户 {customer.name} 数据处理完成，共 {len(group_stats)} 个群组")
                
                # 构建排行榜
                api_logger.info("[CheckInService] 开始构建排行榜...")
                self._rebuild_all_leaderboards()
                api_logger.info("[CheckInService] 排行榜构建完成")
                
                api_logger.info(f"[CheckInService] 打卡数据加载完成，共 {len(self._customer_data)} 个客户")
                
        except Exception as e:
            import traceback
            error_traceback = traceback.format_exc()
            api_logger.error(f"[CheckInService] 加载打卡数据失败: {str(e)}")
            api_logger.error(f"[CheckInService] 加载打卡数据异常堆栈:\n{error_traceback}")
            raise
    
    def _rebuild_all_leaderboards(self):
        """重建所有群组的排行榜"""
        with self._leaderboard_lock:
            self._leaderboards.clear()
            
            # 收集所有群组名
            all_groups = set()
            for customer_data in self._customer_data.values():
                all_groups.update(customer_data["group_stats"].keys())
            
            api_logger.info(f"[CheckInService] 找到 {len(all_groups)} 个群组需要构建排行榜: {all_groups}")
            
            # 为每个群组构建排行榜
            for idx, group_name in enumerate(all_groups, 1):
                api_logger.info(f"[CheckInService] 构建排行榜 {idx}/{len(all_groups)}: {group_name}")
                self._update_group_leaderboards(group_name)
                api_logger.info(f"[CheckInService] 群组 {group_name} 排行榜构建完成")
    
    def _update_group_leaderboards(self, group_name: str):
        """
        更新指定群组的排行榜
        
        Args:
            group_name: 群组名
        """
        continuous_list = []
        total_list = []
        
        today_str = date.today().isoformat()
        
        for customer_id, customer_data in self._customer_data.items():
            group_stats = customer_data["group_stats"].get(group_name)
            if not group_stats:
                continue
            
            # 优先使用群组中的name字段，如果没有则使用微信名或客户名
            group_name_value = group_stats.get("name")
            if group_name_value and group_name_value.strip():
                display_name = group_name_value.strip()
            else:
                display_name = self._get_display_name(customer_id)
            
            continuous_count = group_stats.get("continuous_count", 0)
            total_count = group_stats.get("total_count", 0)
            last_date = group_stats.get("last_date", "")
            today_checked = (last_date == today_str)
            
            # 累计签到榜：所有有打卡记录的用户
            if total_count > 0:
                total_list.append((customer_id, display_name, total_count))
            
            # 连续签到榜：只显示今日已打卡的用户
            if today_checked and continuous_count > 0:
                continuous_list.append((customer_id, display_name, continuous_count))
        
        # 排序
        continuous_list.sort(key=lambda x: x[2], reverse=True)  # 按连续天数降序
        total_list.sort(key=lambda x: x[2], reverse=True)  # 按累计次数降序
        
        # 注意：此方法由 _rebuild_all_leaderboards 调用，该调用者已经持有 _leaderboard_lock
        # 因此这里不需要再次获取锁，避免死锁
        if group_name not in self._leaderboards:
            self._leaderboards[group_name] = {}
        self._leaderboards[group_name]["continuous_leaderboard"] = continuous_list
        self._leaderboards[group_name]["total_leaderboard"] = total_list
    
    def _handle_checkin(
        self, 
        group_name: str, 
        sender_name: str, 
        sender_id: str,
        moods: List[str],
        checkin_phrases: List[str]
    ) -> Dict[str, Any]:
        """
        处理打卡/签到命令
        
        Args:
            group_name: 群组名
            sender_name: 发送者微信名
            sender_id: 发送者ID
            moods: 今日心情数组
            checkin_phrases: 签到语数组
        
        Returns:
            处理结果Dict
        """
        try:
            # 查找或创建客户
            customer = self._find_or_create_customer(sender_name, sender_id)
            if not customer:
                return {
                    "success": False,
                    "message": "查找或创建客户失败"
                }
            
            today = date.today()
            today_str = today.isoformat()
            now = datetime.now()
            timestamp_str = now.strftime("%Y-%m-%d %H:%M:%S")
            time_str = now.strftime("%H:%M:%S")
            
            # 从数据库读取打卡数据（新格式）
            checkins_data = {}
            if customer.notes:
                try:
                    notes_data = json.loads(customer.notes)
                    checkins_data = notes_data.get("checkins", {})
                    # 如果是旧格式（数组），清空并保存
                    if isinstance(checkins_data, list):
                        api_logger.info(f"[CheckInService] 检测到客户 {customer.name} 使用旧格式数据，清空旧数据")
                        checkins_data = {}
                        notes_data = {"checkins": checkins_data}
                        customer.notes = json.dumps(notes_data, ensure_ascii=False)
                        self.db.commit()
                except (json.JSONDecodeError, AttributeError, TypeError):
                    checkins_data = {}
            
            # 获取该群组的打卡信息
            group_checkin = checkins_data.get(group_name, {})
            last_date = group_checkin.get("last_date", "")
            total_count = group_checkin.get("total_count", 0)
            continuous_count = group_checkin.get("continuous_count", 0)
            existing_group_name = group_checkin.get("name")  # 保留已有的群组name字段
            
            # 检查今日是否已打卡
            if last_date == today_str:
                # 今日已打卡，返回失败消息
                hours_until_tomorrow = self._calculate_hours_until_tomorrow()
                # 获取显示名称（优先使用群组name，其次微信号，最后客户名）
                if existing_group_name and existing_group_name.strip():
                    display_name = existing_group_name.strip()
                else:
                    display_name = self._get_display_name(customer.id)
                message = f"""@{display_name}
❌打卡失败❌
⏰剩余冷却: {hours_until_tomorrow}小时"""
                return self._send_message(group_name, display_name, message)
            
            # 今日未打卡，执行打卡
            with self._data_lock:
                # 更新连续打卡次数
                new_continuous_count = self._update_continuous_count(
                    last_date, today, continuous_count
                )
                
                # 更新累计打卡次数
                new_total_count = total_count + 1
                
                # 更新该群组的打卡信息，保留已有的name字段
                new_group_checkin = {
                    "last_date": today_str,
                    "last_timestamp": timestamp_str,
                    "total_count": new_total_count,
                    "continuous_count": new_continuous_count
                }
                # 如果已有name字段，则保留它
                if existing_group_name:
                    new_group_checkin["name"] = existing_group_name
                
                checkins_data[group_name] = new_group_checkin
                
                # 保存到数据库
                notes_data = {"checkins": checkins_data}
                customer.notes = json.dumps(notes_data, ensure_ascii=False)
                self.db.commit()
                
                # 更新内存数据
                if customer.id not in self._customer_data:
                    self._customer_data[customer.id] = {
                        "name": customer.name,
                        "wechat_id": customer.wechat_id,
                        "group_stats": {}
                    }
                
                customer_data = self._customer_data[customer.id]
                # 确保 wechat_id 是最新的（可能客户信息已更新）
                customer_data["wechat_id"] = customer.wechat_id
                # 更新内存数据，保留已有的name字段
                group_stats_entry = {
                    "last_date": today_str,
                    "last_timestamp": timestamp_str,
                    "total_count": new_total_count,
                    "continuous_count": new_continuous_count,
                    "today_checked": True
                }
                # 如果已有name字段，则保留它
                if existing_group_name:
                    group_stats_entry["name"] = existing_group_name
                customer_data["group_stats"][group_name] = group_stats_entry
                
                # 更新排行榜
                self._update_group_leaderboards(group_name)
            
            # 随机选择心情和签到语
            mood = random.choice(moods) if moods else "开心"
            phrase = random.choice(checkin_phrases) if checkin_phrases else "人生如逆旅"
            
            # 获取显示名称（优先使用群组name，其次微信号，最后客户名）
            if existing_group_name and existing_group_name.strip():
                display_name = existing_group_name.strip()
            else:
                display_name = self._get_display_name(customer.id)
            
            # 格式化消息
            message = self._format_checkin_message(
                display_name, mood, phrase, new_continuous_count, new_total_count, time_str
            )
            return self._send_message(group_name, display_name, message)
            
        except Exception as e:
            api_logger.error(f"[CheckInService] 处理打卡失败: {str(e)}")
            import traceback
            api_logger.error(f"[CheckInService] 异常堆栈: {traceback.format_exc()}")
            return {
                "success": False,
                "message": f"打卡失败: {str(e)}"
            }
    
    def _handle_continuous_leaderboard(self, group_name: str) -> Dict[str, Any]:
        """
        处理连续签到榜命令
        
        Args:
            group_name: 群组名
        
        Returns:
            处理结果Dict
        """
        try:
            with self._leaderboard_lock:
                leaderboard_data = self._leaderboards.get(group_name, {})
                continuous_list = leaderboard_data.get("continuous_leaderboard", [])
            
            if not continuous_list:
                message = "===连续签到排行榜===\n暂无数据"
                return self._send_message(group_name, None, message)
            
            # 格式化排行榜
            message_lines = ["===连续签到排行榜==="]
            for rank, (customer_id, name, continuous) in enumerate(continuous_list, 1):
                message_lines.append(f"🎈{rank}: {continuous} {name}")
            
            message = "\n".join(message_lines)
            return self._send_message(group_name, None, message)
            
        except Exception as e:
            api_logger.error(f"[CheckInService] 处理连续签到榜失败: {str(e)}")
            return {
                "success": False,
                "message": f"查询失败: {str(e)}"
            }
    
    def _handle_total_leaderboard(self, group_name: str) -> Dict[str, Any]:
        """
        处理累计签到榜命令
        
        Args:
            group_name: 群组名
        
        Returns:
            处理结果Dict
        """
        try:
            with self._leaderboard_lock:
                leaderboard_data = self._leaderboards.get(group_name, {})
                total_list = leaderboard_data.get("total_leaderboard", [])
            
            if not total_list:
                message = "===累计签到排行榜===\n暂无数据"
                return self._send_message(group_name, None, message)
            
            # 格式化排行榜
            message_lines = ["===累计签到排行榜==="]
            for rank, (customer_id, name, total) in enumerate(total_list, 1):
                message_lines.append(f"🎈{rank}: {total} {name}")
            
            message = "\n".join(message_lines)
            return self._send_message(group_name, None, message)
            
        except Exception as e:
            api_logger.error(f"[CheckInService] 处理累计签到榜失败: {str(e)}")
            return {
                "success": False,
                "message": f"查询失败: {str(e)}"
            }
    
    def _format_checkin_message(
        self,
        display_name: str,
        mood: str,
        phrase: str,
        continuous: int,
        total: int,
        time_str: str
    ) -> str:
        """
        格式化打卡成功消息
        
        Args:
            display_name: 显示名称（优先使用群组name，其次微信号，最后客户名）
            mood: 今日心情
            phrase: 签到语
            continuous: 连续签到天数
            total: 累计签到次数
            time_str: 签到时间（时:分:秒格式）
        
        Returns:
            格式化后的消息字符串
        """
        message = f"""@{display_name}
╭┈┈┈✨签到成功✨┈┈┈╮

 😊 今日心情：{mood}

 📝 签到语：   {phrase}

 🗓 连续签到：{continuous} ❣ 累计：{total}

 📅 签到时间:{time_str}

╰┈┈┈┈┈┈┈┈┈┈┈┈╯

—✨今日运势满分✨—"""
        return message
    
    def _find_or_create_customer(self, sender_name: str, sender_id: str) -> Optional[Customer]:
        """
        查找或创建客户
        
        Args:
            sender_name: 微信名
            sender_id: 发送者ID
        
        Returns:
            Customer 对象或 None
        """
        try:
            # 先尝试通过姓名查找
            customer = self.db.query(Customer).filter(Customer.name == sender_name).first()
            
            if customer:
                api_logger.info(f"[CheckInService] 找到现有客户: {customer.name} (ID: {customer.id})")
                return customer
            
            # 如果不存在，创建新客户
            api_logger.info(f"[CheckInService] 未找到客户，创建新客户: {sender_name}")
            customer_data = CustomerCreate(
                name=sender_name,
                phone=None,
                wechat_id=sender_id if sender_id else None,
                status="active"
            )
            customer = self.order_service.create_customer(customer_data)
            api_logger.info(f"[CheckInService] 创建新客户: {customer.name} (ID: {customer.id})")
            
            # 初始化内存数据
            with self._data_lock:
                self._customer_data[customer.id] = {
                    "name": customer.name,
                    "wechat_id": customer.wechat_id,
                    "group_stats": {}
                }
            
            return customer
            
        except Exception as e:
            api_logger.error(f"[CheckInService] 查找或创建客户失败: {str(e)}")
            return None
    
    def _send_message(
        self,
        group_name: Optional[str],
        sender_name: Optional[str],
        content: str,
        message_type: MessageType = MessageType.TEXT
    ) -> Dict[str, Any]:
        """发送消息"""
        try:
            if not group_name:
                return {
                    "success": False,
                    "message": "缺少群组/私聊名称"
                }
            
            from core.wechat_manager import get_wechat_service
            wechat_service = get_wechat_service()
            message_send = MessageSend(
                chat_id=group_name,
                content=content,
                message_type=message_type
            )
            send_result = wechat_service.send_message(message_send)
            if send_result.success:
                api_logger.info(f"[CheckInService] 消息发送成功到: {group_name}, 类型: {message_type}")
                return {
                    "success": True,
                    "message": content if message_type == MessageType.TEXT else f"文件: {content}"
                }
            else:
                api_logger.warning(f"[CheckInService] 消息发送失败: {send_result.error}")
                return {
                    "success": False,
                    "message": f"发送消息失败: {send_result.error}"
                }
        except Exception as e:
            api_logger.error(f"[CheckInService] 发送消息异常: {str(e)}")
            return {
                "success": False,
                "message": f"发送消息异常: {str(e)}"
            }

