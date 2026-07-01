"""
企业微信第三方API定时任务服务

每天2点检查过期实例并调用停止API
"""
import logging
from datetime import datetime, time
from typing import List, Dict, Any
from sqlalchemy.orm import Session
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from services.wecom_third_party_service import WeComThirdPartyInstanceRepository
from services.wecom_third_party_service import WeComThirdPartyService
from utils.wecom_license_generator import is_license_expired
from config.logging import api_logger

logger = logging.getLogger(__name__)


class WeComThirdPartyScheduler:
    """企业微信第三方API定时任务服务"""
    
    def __init__(self, db: Session, server_url: str):
        """
        初始化定时任务服务
        
        Args:
            db: 数据库会话
            server_url: 第三方API服务器地址
        """
        self.db = db
        self.server_url = server_url
        self.repo = WeComThirdPartyInstanceRepository(db)
        self.scheduler = BackgroundScheduler()
        self._setup_scheduler()
    
    def _setup_scheduler(self):
        """设置定时任务"""
        # 每天2点执行检查过期实例任务
        self.scheduler.add_job(
            self.check_expired_instances_job,
            trigger=CronTrigger(hour=2, minute=0),
            id='wecom_third_party_check_expired',
            name='检查企业微信第三方API过期实例',
            replace_existing=True
        )
    
    def start(self):
        """启动定时任务"""
        if not self.scheduler.running:
            self.scheduler.start()
            logger.info("企业微信第三方API定时任务服务已启动")
    
    def stop(self):
        """停止定时任务"""
        if self.scheduler.running:
            self.scheduler.shutdown()
            logger.info("企业微信第三方API定时任务服务已停止")
    
    def check_expired_instances_job(self):
        """定时任务：检查过期实例"""
        logger.info("开始执行定时任务：检查过期实例")
        try:
            result = self.check_expired_instances(self.server_url)
            logger.info(f"定时任务执行完成: {result}")
        except Exception as e:
            logger.error(f"定时任务执行失败: {e}", exc_info=True)
    
    def check_expired_instances(self, server_url: str) -> Dict[str, Any]:
        """
        检查过期实例并停止
        
        每天2点执行此任务
        
        Args:
            server_url: 第三方API服务器地址
        
        Returns:
            执行结果统计
        """
        logger.info("开始检查过期实例")
        
        repo = self.repo
        db = self.db
        
        result = {
            'total_checked': 0,
            'expired_count': 0,
            'stopped_count': 0,
            'error_count': 0,
            'errors': []
        }
        
        try:
            # 获取所有实例
            instances = repo.get_multi()
            result['total_checked'] = len(instances)
            
            service = WeComThirdPartyService(server_url, db)
            
            for instance in instances:
                try:
                    # 检查授权码是否过期
                    if is_license_expired(instance.license_code):
                        result['expired_count'] += 1
                        logger.info(f"发现过期实例: {instance.guid}")
                        
                        # 如果实例状态不是已停止，尝试停止
                        if instance.status != -1:
                            try:
                                service.stop_instance(instance.guid, instance.license_code)
                                # 更新状态为-1
                                repo.update_status(instance.guid, -1)
                                result['stopped_count'] += 1
                                logger.info(f"已停止过期实例: {instance.guid}")
                            except Exception as e:
                                # 即使停止失败，也更新状态为-1
                                repo.update_status(instance.guid, -1)
                                result['error_count'] += 1
                                error_msg = f"停止实例 {instance.guid} 失败: {str(e)}"
                                result['errors'].append(error_msg)
                                logger.error(error_msg)
                    
                    # 也检查数据库中的过期时间
                    elif instance.expire_time and instance.expire_time < datetime.now():
                        result['expired_count'] += 1
                        logger.info(f"发现过期实例（按过期时间）: {instance.guid}")
                        
                        # 更新状态为-1
                        repo.update_status(instance.guid, -1)
                        
                        # 尝试停止实例
                        if instance.status != -1:
                            try:
                                service.stop_instance(instance.guid, instance.license_code)
                                result['stopped_count'] += 1
                                logger.info(f"已停止过期实例: {instance.guid}")
                            except Exception as e:
                                result['error_count'] += 1
                                error_msg = f"停止实例 {instance.guid} 失败: {str(e)}"
                                result['errors'].append(error_msg)
                                logger.error(error_msg)
                
                except Exception as e:
                    result['error_count'] += 1
                    error_msg = f"检查实例 {instance.guid} 时出错: {str(e)}"
                    result['errors'].append(error_msg)
                    logger.error(error_msg, exc_info=True)
            
            logger.info(f"过期实例检查完成: 总计={result['total_checked']}, "
                       f"过期={result['expired_count']}, 已停止={result['stopped_count']}, "
                       f"错误={result['error_count']}")
            
        except Exception as e:
            logger.error(f"检查过期实例失败: {e}", exc_info=True)
            result['errors'].append(f"检查过程出错: {str(e)}")
        
        return result

