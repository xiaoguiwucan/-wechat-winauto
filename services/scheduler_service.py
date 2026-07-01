"""
定时任务调度器服务
"""
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class SchedulerService:
    """定时任务调度器服务"""
    
    def __init__(self, db: Session):
        logger.info("初始化定时任务调度器服务")
        self.db = db
        from services.unified_broadcast_service import UnifiedBroadcastService
        from services.external_api_config_service import ExternalApiConfigService
        self.broadcast_service = UnifiedBroadcastService(db)
        self.external_api_service = ExternalApiConfigService(db)
        self.running = False
        self.check_interval = 60  # 检查间隔（秒），支持分钟级检查
        self._scheduler_thread = None
        self._stop_event = threading.Event()
        self._active_configs: Dict[int, Dict[str, Any]] = {}  # 修复类型注解
        logger.info(f"定时任务调度器服务初始化完成，检查间隔: {self.check_interval}秒")
    
    def start_scheduler(self):
        """启动定时任务调度器"""
        logger.info("尝试启动定时任务调度器")
        
        if self.running:
            logger.warning("定时任务调度器已在运行，跳过启动操作")
            return
        
        logger.info("设置调度器状态为运行中")
        self.running = True
        self._stop_event.clear()
        
        # 在后台线程中启动调度器
        logger.info("创建调度器后台线程")
        self._scheduler_thread = threading.Thread(
            target=self._scheduler_loop,
            daemon=True,
            name="SchedulerService"
        )
        
        logger.info("启动调度器后台线程")
        self._scheduler_thread.start()
        
        logger.info(f"定时任务调度器已启动，线程ID: {self._scheduler_thread.ident}, 线程名称: {self._scheduler_thread.name}")
    
    def stop_scheduler(self):
        """停止定时任务调度器"""
        logger.info("尝试停止定时任务调度器")
        
        if not self.running:
            logger.info("调度器未运行，无需停止")
            return
        
        logger.info("设置调度器状态为停止中")
        self.running = False
        self._stop_event.set()
        
        if self._scheduler_thread and self._scheduler_thread.is_alive():
            logger.info(f"等待调度器线程停止，线程ID: {self._scheduler_thread.ident}")
            self._scheduler_thread.join(timeout=5)
            
            if self._scheduler_thread.is_alive():
                logger.warning("定时任务调度器线程未能在5秒内停止，线程可能仍在运行")
            else:
                logger.info("调度器线程已成功停止")
        else:
            logger.info("调度器线程不存在或未运行")
        
        logger.info("定时任务调度器已停止")
    
    def _scheduler_loop(self):
        """调度器主循环"""
        thread_id = threading.current_thread().ident
        logger.info(f"定时任务调度器线程已启动，线程ID: {thread_id}")
        
        loop_count = 0
        last_check_time = None
        
        try:
            while self.running and not self._stop_event.is_set():
                loop_count += 1
                current_time = datetime.now()
                
                logger.debug(f"调度器循环 #{loop_count} 开始，当前时间: {current_time}")
                
                try:
                    # 检查并执行定时任务
                    logger.debug(f"开始检查并执行定时任务")
                    start_time = time.time()
                    self._check_and_execute_configs()
                    # 检查并执行外部API配置
                    self._check_and_execute_external_apis()
                    execution_time = time.time() - start_time
                    logger.debug(f"定时任务检查完成，耗时: {execution_time:.3f}秒")
                    
                    last_check_time = current_time
                    
                    # 使用事件等待，支持优雅停止
                    logger.debug(f"等待 {self.check_interval} 秒后进入下一次检查")
                    if self._stop_event.wait(self.check_interval):
                        logger.info("收到停止信号，退出调度器循环")
                        break
                        
                except Exception as e:
                    logger.error(f"定时任务调度器循环 #{loop_count} 异常: {str(e)}", exc_info=True)
                    logger.info("异常后等待10秒再继续")
                    time.sleep(10)  # 异常后等待10秒再继续
                    
        except Exception as e:
            logger.error(f"定时任务调度器线程异常: {str(e)}", exc_info=True)
        finally:
            logger.info(f"定时任务调度器线程已退出，总循环次数: {loop_count}, 最后检查时间: {last_check_time}")
    
    def _check_and_execute_configs(self):
        """检查并执行定时配置"""
        from core.license_guard import require_worker_capability
        if not require_worker_capability("scheduler._check_and_execute_configs"):
            return
        logger.debug("开始检查并执行定时配置")
        
        try:
            # 获取所有启用的定时配置
            logger.debug("获取启用的定时配置")
            configs_result = self.broadcast_service.get_configs(filters={"enabled": True}, limit=None)
            
            if configs_result.get("code") != 200:
                logger.error(f"获取定时配置失败，返回码: {configs_result.get('code')}, 消息: {configs_result.get('message')}")
                return
            
            configs = configs_result.get("data", [])
            current_time = datetime.now()
            
            logger.info(f"获取到 {len(configs)} 个启用的定时配置，当前时间: {current_time}")
            
            executed_count = 0
            skipped_count = 0
            error_count = 0
            
            for config_data in configs:
                if not self.running or self._stop_event.is_set():
                    logger.info("调度器已停止，中断定时任务检查")
                    break
                
                try:
                    logger.debug(f"检查定时配置: {config_data['name']} (ID: {config_data['id']})")
                    logger.debug(f"配置状态: enabled={config_data['enabled']}, status={config_data['status']}, next_run={config_data['next_run']}")
                    
                    # 检查是否需要执行
                    if self._should_execute_config(config_data, current_time):
                        logger.info(f"执行定时配置: {config_data['name']} (ID: {config_data['id']})")
                        
                        # 将任务添加到队列
                        logger.debug(f"将任务 {config_data['name']} 添加到队列")
                        result = self.broadcast_service.add_to_queue(config_data['id'])
                        
                        if result.get("code") == 200:
                            logger.info(f"定时配置 {config_data['name']} (ID: {config_data['id']}) 已成功添加到队列")
                            executed_count += 1
                        else:
                            logger.error(f"添加定时配置 {config_data['name']} (ID: {config_data['id']}) 到队列失败: {result.get('message')}")
                            error_count += 1
                    else:
                        logger.debug(f"定时配置 {config_data['name']} (ID: {config_data['id']}) 暂不执行")
                        skipped_count += 1
                    
                except Exception as e:
                    logger.error(f"处理定时配置 {config_data['name']} (ID: {config_data['id']}) 时出错: {str(e)}", exc_info=True)
                    error_count += 1
                    
            logger.info(f"定时配置检查完成 - 执行: {executed_count}, 跳过: {skipped_count}, 错误: {error_count}")
                    
        except Exception as e:
            logger.error(f"检查定时配置失败: {str(e)}", exc_info=True)
    
    def _check_and_execute_external_apis(self):
        """检查并执行外部API配置"""
        from core.license_guard import require_worker_capability
        if not require_worker_capability("scheduler._check_and_execute_external_apis"):
            return
        logger.debug("开始检查并执行外部API配置")
        
        try:
            # 获取所有启用的外部API配置
            logger.debug("获取启用的外部API配置")
            configs_result = self.external_api_service.get_configs(filters={"enabled": True})
            
            if configs_result.get("code") != 200:
                logger.error(f"获取外部API配置失败，返回码: {configs_result.get('code')}, 消息: {configs_result.get('message')}")
                return
            
            configs_data = configs_result.get("data", {}).get("configs", [])
            current_time = datetime.now()
            
            logger.info(f"获取到 {len(configs_data)} 个启用的外部API配置，当前时间: {current_time}")
            
            executed_count = 0
            skipped_count = 0
            error_count = 0
            
            for config_data in configs_data:
                if not self.running or self._stop_event.is_set():
                    logger.info("调度器已停止，中断外部API配置检查")
                    break
                
                try:
                    logger.debug(f"检查外部API配置: {config_data['name']} (ID: {config_data['id']})")
                    logger.debug(f"配置状态: enabled={config_data['enabled']}, status={config_data['status']}, next_run={config_data.get('next_run')}")
                    
                    # 检查是否需要执行
                    if self._should_execute_external_api_config(config_data, current_time):
                        logger.info(f"执行外部API配置: {config_data['name']} (ID: {config_data['id']})")
                        
                        # 执行外部API任务
                        result = self.external_api_service.check_and_execute(config_data['id'])
                        
                        if result.get("code") == 200:
                            logger.info(f"外部API配置 {config_data['name']} (ID: {config_data['id']}) 执行成功")
                            executed_count += 1
                        else:
                            logger.error(f"执行外部API配置 {config_data['name']} (ID: {config_data['id']}) 失败: {result.get('message')}")
                            error_count += 1
                    else:
                        logger.debug(f"外部API配置 {config_data['name']} (ID: {config_data['id']}) 暂不执行")
                        skipped_count += 1
                    
                except Exception as e:
                    logger.error(f"处理外部API配置 {config_data['name']} (ID: {config_data['id']}) 时出错: {str(e)}", exc_info=True)
                    error_count += 1
            
            logger.info(f"外部API配置检查完成 - 执行: {executed_count}, 跳过: {skipped_count}, 错误: {error_count}")
                    
        except Exception as e:
            # logger.error(f"检查外部API配置失败: {str(e)}", exc_info=True)
            logger.error(f"检查外部API配置失败")
    
    def _should_execute_external_api_config(self, config_data: Dict[str, Any], current_time: datetime) -> bool:
        """检查外部API配置是否应该执行"""
        logger.debug(f"检查外部API配置 {config_data['name']} (ID: {config_data['id']}) 是否应该执行")
        
        try:
            # 如果配置未启用，跳过
            if not config_data.get('enabled'):
                logger.debug(f"配置 {config_data['name']} 未启用，跳过执行")
                return False
            
            # 如果配置状态不是active，跳过
            if config_data.get('status') != "active":
                logger.debug(f"配置 {config_data['name']} 状态为 {config_data.get('status')}，不是active状态，跳过执行")
                return False
            
            # 检查是否到了执行时间
            next_run_str = config_data.get('next_run')
            if next_run_str:
                # 如果是字符串，转换为datetime对象
                if isinstance(next_run_str, str):
                    try:
                        # 处理ISO格式的时间字符串
                        if next_run_str.endswith('Z'):
                            # UTC时间，转换为本地时间
                            next_run = datetime.fromisoformat(next_run_str[:-1]).replace(tzinfo=timezone.utc).astimezone()
                        elif '+' in next_run_str or '-' in next_run_str[10:]:  # 包含时区信息
                            # 有时区信息，转换为本地时间
                            next_run = datetime.fromisoformat(next_run_str).astimezone()
                        else:
                            # 没有时区信息，假设是本地时间
                            next_run = datetime.fromisoformat(next_run_str)
                    except ValueError as e:
                        logger.error(f"解析时间字符串失败: {next_run_str}, 错误: {str(e)}")
                        return False
                else:
                    next_run = next_run_str
                
                # 确保next_run是datetime对象
                if isinstance(next_run, datetime):
                    # 确保两个时间都是naive datetime对象（没有时区信息）以便比较
                    if next_run.tzinfo is not None:
                        next_run = next_run.replace(tzinfo=None)
                    if current_time.tzinfo is not None:
                        current_time = current_time.replace(tzinfo=None)
                    
                    if next_run <= current_time:
                        logger.debug(f"配置 {config_data['name']} 到达执行时间: {next_run} <= {current_time}")
                        return True
                    
                    logger.debug(f"配置 {config_data['name']} 下次执行时间: {next_run}, 当前时间: {current_time}, 暂不执行")
                else:
                    logger.warning(f"配置 {config_data['name']} 的next_run不是有效的datetime对象: {type(next_run)}")
            else:
                logger.debug(f"配置 {config_data['name']} 没有设置下次执行时间")
            
            return False
            
        except Exception as e:
            logger.error(f"检查外部API配置 {config_data['name']} (ID: {config_data['id']}) 执行条件时出错: {str(e)}", exc_info=True)
            return False
    
    def _should_execute_config(self, config_data: Dict[str, Any], current_time: datetime) -> bool:
        """检查定时配置是否应该执行"""
        logger.debug(f"检查定时配置 {config_data['name']} (ID: {config_data['id']}) 是否应该执行")
        
        try:
            # 如果配置未启用，跳过
            if not config_data.get('enabled'):
                logger.debug(f"配置 {config_data['name']} 未启用，跳过执行")
                return False
            
            # 如果配置状态不是active，跳过
            if config_data.get('status') != "active":
                logger.debug(f"配置 {config_data['name']} 状态为 {config_data.get('status')}，不是active状态，跳过执行")
                return False
            
            # 检查是否到了执行时间
            next_run_str = config_data.get('next_run')
            if next_run_str:
                # 如果是字符串，转换为datetime对象
                if isinstance(next_run_str, str):
                    try:
                        # 处理ISO格式的时间字符串
                        if next_run_str.endswith('Z'):
                            # UTC时间，转换为本地时间
                            next_run = datetime.fromisoformat(next_run_str[:-1]).replace(tzinfo=timezone.utc).astimezone()
                        elif '+' in next_run_str or '-' in next_run_str[10:]:  # 包含时区信息
                            # 有时区信息，转换为本地时间
                            next_run = datetime.fromisoformat(next_run_str).astimezone()
                        else:
                            # 没有时区信息，假设是本地时间
                            next_run = datetime.fromisoformat(next_run_str)
                    except ValueError as e:
                        logger.error(f"解析时间字符串失败: {next_run_str}, 错误: {str(e)}")
                        return False
                else:
                    next_run = next_run_str
                
                # 确保next_run是datetime对象
                if isinstance(next_run, datetime):
                    # 确保两个时间都是naive datetime对象（没有时区信息）以便比较
                    if next_run.tzinfo is not None:
                        next_run = next_run.replace(tzinfo=None)
                    if current_time.tzinfo is not None:
                        current_time = current_time.replace(tzinfo=None)
                    
                    if next_run <= current_time:
                        logger.debug(f"配置 {config_data['name']} 到达执行时间: {next_run} <= {current_time}")
                        return True
                    
                    logger.debug(f"配置 {config_data['name']} 下次执行时间: {next_run}, 当前时间: {current_time}, 暂不执行")
                else:
                    logger.warning(f"配置 {config_data['name']} 的next_run不是有效的datetime对象: {type(next_run)}")
            else:
                logger.debug(f"配置 {config_data['name']} 没有设置下次执行时间")
            
            return False
            
        except Exception as e:
            logger.error(f"检查定时配置 {config_data['name']} (ID: {config_data['id']}) 执行条件时出错: {str(e)}", exc_info=True)
            return False
    
    def refresh_configs(self):
        """刷新定时配置"""
        logger.info("开始刷新定时配置")
        
        try:
            # 重新加载所有定时配置
            logger.debug("重新加载所有定时配置")
            configs_result = self.broadcast_service.get_configs(limit=None)
            
            if configs_result.get("code") == 200:
                configs = configs_result.get("data", [])
                logger.info(f"成功加载 {len(configs)} 个定时配置")
                
                # 记录配置详情
                for config in configs:
                    logger.debug(f"配置详情 - 名称: {config['name']}, ID: {config['id']}, 启用: {config['enabled']}, 状态: {config['status']}, 下次执行: {config['next_run']}")
            else:
                logger.error(f"刷新定时配置失败，返回码: {configs_result.get('code')}, 消息: {configs_result.get('message')}")
                
        except Exception as e:
            logger.error(f"刷新定时配置时出错: {str(e)}", exc_info=True)
    
    def get_scheduler_status(self) -> Dict[str, Any]:
        """获取调度器状态"""
        logger.debug("获取调度器状态")
        
        try:
            # 获取定时配置统计
            logger.debug("获取定时配置统计信息")
            configs_result = self.broadcast_service.get_configs(limit=None)
            
            if configs_result.get("code") == 200:
                configs = configs_result.get("data", [])
                total_configs = len(configs)
                enabled_configs = len([c for c in configs if c.get('enabled')])
                active_configs = len([c for c in configs if c.get('status') == "active"])
                
                logger.debug(f"配置统计 - 总数: {total_configs}, 启用: {enabled_configs}, 活跃: {active_configs}")
                
                # 计算下次执行时间
                next_execution = None
                if enabled_configs > 0:
                    next_times = [c.get('next_run') for c in configs if c.get('enabled') and c.get('next_run')]
                    if next_times:
                        # 过滤掉None值并转换为datetime对象进行比较
                        valid_times = []
                        for time_str in next_times:
                            if time_str:
                                try:
                                    if isinstance(time_str, str):
                                        # 处理ISO格式的时间字符串
                                        if time_str.endswith('Z'):
                                            # UTC时间，转换为本地时间
                                            dt = datetime.fromisoformat(time_str[:-1]).replace(tzinfo=timezone.utc).astimezone()
                                        elif '+' in time_str or '-' in time_str[10:]:
                                            # 有时区信息，转换为本地时间
                                            dt = datetime.fromisoformat(time_str).astimezone()
                                        else:
                                            # 没有时区信息，假设是本地时间
                                            dt = datetime.fromisoformat(time_str)
                                    else:
                                        dt = time_str
                                    valid_times.append(dt)
                                except Exception as e:
                                    logger.warning(f"解析时间字符串失败: {time_str}, 错误: {str(e)}")
                                    continue
                        
                        if valid_times:
                            next_execution = min(valid_times).isoformat()
                            logger.debug(f"下次执行时间: {next_execution}")
                
                status_info = {
                    "status": "running" if self.running else "stopped",
                    "thread_alive": self._scheduler_thread.is_alive() if self._scheduler_thread else False,
                    "total_configs": total_configs,
                    "enabled_configs": enabled_configs,
                    "active_configs": active_configs,
                    "next_execution": next_execution,
                    "last_check": datetime.now().isoformat()
                }
                
                logger.debug(f"调度器状态: {status_info}")
                return status_info
            else:
                logger.error(f"获取定时配置失败，返回码: {configs_result.get('code')}, 消息: {configs_result.get('message')}")
                return {
                    "status": "error",
                    "error": "获取定时配置失败"
                }
                
        except Exception as e:
            logger.error(f"获取调度器状态失败: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "error": str(e)
            }
    
    def is_running(self) -> bool:
        """检查调度器是否正在运行"""
        is_running = self.running and self._scheduler_thread and self._scheduler_thread.is_alive()
        logger.debug(f"调度器运行状态检查: {is_running} (running={self.running}, thread_alive={self._scheduler_thread.is_alive() if self._scheduler_thread else False})")
        return is_running
