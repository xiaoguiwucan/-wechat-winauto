"""
系统监控工具

提供系统性能监控、服务健康检查、资源使用统计等功能。
"""

import os
import sys
import time
import json
import psutil
import logging
import platform
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional, Tuple
from pathlib import Path
import subprocess
import socket
import threading
from collections import defaultdict, deque

logger = logging.getLogger(__name__)


class SystemMonitor:
    """系统监控器"""
    
    def __init__(self):
        self.boot_time = psutil.boot_time()
        self.start_time = time.time()
        self.metrics_history = defaultdict(lambda: deque(maxlen=1000))
        self.alert_thresholds = {
            'cpu_usage': 80.0,
            'memory_usage': 85.0,
            'disk_usage': 90.0,
            'load_average': 5.0
        }
    
    def get_system_info(self) -> Dict[str, Any]:
        """获取系统基本信息"""
        try:
            return {
                'hostname': platform.node(),
                'platform': platform.platform(),
                'system': platform.system(),
                'release': platform.release(),
                'version': platform.version(),
                'machine': platform.machine(),
                'processor': platform.processor(),
                'architecture': platform.architecture(),
                'python_version': platform.python_version(),
                'boot_time': datetime.fromtimestamp(self.boot_time),
                'timezone': str(datetime.now().astimezone().tzinfo),
                'uptime_seconds': time.time() - self.boot_time,
                'process_count': len(psutil.pids()),
                'cpu_count': psutil.cpu_count(),
                'cpu_count_logical': psutil.cpu_count(logical=True)
            }
        except Exception as e:
            logger.error(f"获取系统信息失败: {e}")
            return {}
    
    def get_cpu_metrics(self) -> Dict[str, Any]:
        """获取CPU指标"""
        try:
            # CPU使用率
            cpu_percent = psutil.cpu_percent(interval=1, percpu=False)
            cpu_percent_per_core = psutil.cpu_percent(interval=1, percpu=True)
            
            # CPU频率
            cpu_freq = psutil.cpu_freq()
            
            # 负载平均值
            if hasattr(os, 'getloadavg'):
                load_avg = os.getloadavg()
            else:
                load_avg = [0, 0, 0]  # Windows不支持
            
            # CPU时间
            cpu_times = psutil.cpu_times()
            
            return {
                'usage_percent': round(cpu_percent, 2),
                'usage_per_core': [round(p, 2) for p in cpu_percent_per_core],
                'frequency_current': cpu_freq.current if cpu_freq else 0,
                'frequency_min': cpu_freq.min if cpu_freq else 0,
                'frequency_max': cpu_freq.max if cpu_freq else 0,
                'load_average_1m': round(load_avg[0], 2),
                'load_average_5m': round(load_avg[1], 2),
                'load_average_15m': round(load_avg[2], 2),
                'times_user': cpu_times.user,
                'times_system': cpu_times.system,
                'times_idle': cpu_times.idle,
                'times_nice': getattr(cpu_times, 'nice', 0),
                'times_iowait': getattr(cpu_times, 'iowait', 0),
                'times_irq': getattr(cpu_times, 'irq', 0),
                'times_softirq': getattr(cpu_times, 'softirq', 0)
            }
        except Exception as e:
            logger.error(f"获取CPU指标失败: {e}")
            return {}
    
    def get_memory_metrics(self) -> Dict[str, Any]:
        """获取内存指标"""
        try:
            # 虚拟内存
            virtual_memory = psutil.virtual_memory()
            
            # 交换内存
            swap_memory = psutil.swap_memory()
            
            return {
                'total_mb': round(virtual_memory.total / 1024 / 1024, 2),
                'available_mb': round(virtual_memory.available / 1024 / 1024, 2),
                'used_mb': round(virtual_memory.used / 1024 / 1024, 2),
                'usage_percent': round(virtual_memory.percent, 2),
                'free_mb': round(virtual_memory.free / 1024 / 1024, 2),
                'buffers_mb': round(getattr(virtual_memory, 'buffers', 0) / 1024 / 1024, 2),
                'cached_mb': round(getattr(virtual_memory, 'cached', 0) / 1024 / 1024, 2),
                'swap_total_mb': round(swap_memory.total / 1024 / 1024, 2),
                'swap_used_mb': round(swap_memory.used / 1024 / 1024, 2),
                'swap_free_mb': round(swap_memory.free / 1024 / 1024, 2),
                'swap_usage_percent': round(swap_memory.percent, 2)
            }
        except Exception as e:
            logger.error(f"获取内存指标失败: {e}")
            return {}
    
    def get_disk_metrics(self) -> Dict[str, Any]:
        """获取磁盘指标"""
        try:
            # 磁盘使用情况
            disk_partitions = psutil.disk_partitions()
            disk_usage_info = []
            
            total_size = 0
            total_used = 0
            total_free = 0
            
            for partition in disk_partitions:
                try:
                    usage = psutil.disk_usage(partition.mountpoint)
                    
                    partition_info = {
                        'device': partition.device,
                        'mountpoint': partition.mountpoint,
                        'fstype': partition.fstype,
                        'total_gb': round(usage.total / 1024 / 1024 / 1024, 2),
                        'used_gb': round(usage.used / 1024 / 1024 / 1024, 2),
                        'free_gb': round(usage.free / 1024 / 1024 / 1024, 2),
                        'usage_percent': round((usage.used / usage.total) * 100, 2)
                    }
                    
                    disk_usage_info.append(partition_info)
                    
                    total_size += usage.total
                    total_used += usage.used
                    total_free += usage.free
                    
                except (PermissionError, OSError):
                    continue
            
            # 磁盘IO统计
            disk_io = psutil.disk_io_counters()
            
            result = {
                'partitions': disk_usage_info,
                'total_size_gb': round(total_size / 1024 / 1024 / 1024, 2),
                'total_used_gb': round(total_used / 1024 / 1024 / 1024, 2),
                'total_free_gb': round(total_free / 1024 / 1024 / 1024, 2),
                'total_usage_percent': round((total_used / total_size) * 100, 2) if total_size > 0 else 0
            }
            
            if disk_io:
                result.update({
                    'io_read_count': disk_io.read_count,
                    'io_write_count': disk_io.write_count,
                    'io_read_bytes': disk_io.read_bytes,
                    'io_write_bytes': disk_io.write_bytes,
                    'io_read_time': disk_io.read_time,
                    'io_write_time': disk_io.write_time
                })
            
            return result
            
        except Exception as e:
            logger.error(f"获取磁盘指标失败: {e}")
            return {}
    
    def get_network_metrics(self) -> Dict[str, Any]:
        """获取网络指标"""
        try:
            # 网络IO统计
            net_io = psutil.net_io_counters()
            
            # 网络连接
            connections = psutil.net_connections()
            connection_stats = defaultdict(int)
            
            for conn in connections:
                connection_stats[conn.status] += 1
            
            # 网络接口
            net_if_addrs = psutil.net_if_addrs()
            net_if_stats = psutil.net_if_stats()
            
            interfaces = []
            for interface_name, addresses in net_if_addrs.items():
                if interface_name in net_if_stats:
                    stats = net_if_stats[interface_name]
                    interface_info = {
                        'name': interface_name,
                        'is_up': stats.isup,
                        'duplex': stats.duplex,
                        'speed': stats.speed,
                        'mtu': stats.mtu,
                        'addresses': []
                    }
                    
                    for addr in addresses:
                        interface_info['addresses'].append({
                            'family': str(addr.family),
                            'address': addr.address,
                            'netmask': addr.netmask,
                            'broadcast': addr.broadcast
                        })
                    
                    interfaces.append(interface_info)
            
            result = {
                'interfaces': interfaces,
                'connection_stats': dict(connection_stats),
                'total_connections': len(connections)
            }
            
            if net_io:
                result.update({
                    'bytes_sent': net_io.bytes_sent,
                    'bytes_recv': net_io.bytes_recv,
                    'packets_sent': net_io.packets_sent,
                    'packets_recv': net_io.packets_recv,
                    'errin': net_io.errin,
                    'errout': net_io.errout,
                    'dropin': net_io.dropin,
                    'dropout': net_io.dropout
                })
            
            return result
            
        except Exception as e:
            logger.error(f"获取网络指标失败: {e}")
            return {}
    
    def get_process_metrics(self) -> Dict[str, Any]:
        """获取进程指标"""
        try:
            processes = []
            total_memory = 0
            total_cpu = 0
            
            # 获取当前进程
            current_process = psutil.Process()
            
            # 获取所有进程信息
            for proc in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_info', 'status']):
                try:
                    proc_info = proc.info
                    memory_mb = proc_info['memory_info'].rss / 1024 / 1024 if proc_info['memory_info'] else 0
                    
                    processes.append({
                        'pid': proc_info['pid'],
                        'name': proc_info['name'],
                        'cpu_percent': proc_info['cpu_percent'] or 0,
                        'memory_mb': round(memory_mb, 2),
                        'status': proc_info['status']
                    })
                    
                    total_memory += memory_mb
                    total_cpu += proc_info['cpu_percent'] or 0
                    
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            
            # 按CPU使用率排序，取前10
            top_processes_cpu = sorted(processes, key=lambda x: x['cpu_percent'], reverse=True)[:10]
            
            # 按内存使用率排序，取前10
            top_processes_memory = sorted(processes, key=lambda x: x['memory_mb'], reverse=True)[:10]
            
            # 当前进程信息
            current_proc_info = {
                'pid': current_process.pid,
                'name': current_process.name(),
                'cpu_percent': current_process.cpu_percent(),
                'memory_mb': round(current_process.memory_info().rss / 1024 / 1024, 2),
                'threads': current_process.num_threads(),
                'connections': len(current_process.connections()),
                'create_time': datetime.fromtimestamp(current_process.create_time()),
                'status': current_process.status()
            }
            
            return {
                'total_processes': len(processes),
                'total_memory_mb': round(total_memory, 2),
                'total_cpu_percent': round(total_cpu, 2),
                'top_processes_cpu': top_processes_cpu,
                'top_processes_memory': top_processes_memory,
                'current_process': current_proc_info
            }
            
        except Exception as e:
            logger.error(f"获取进程指标失败: {e}")
            return {}
    
    def get_comprehensive_metrics(self) -> Dict[str, Any]:
        """获取综合系统指标"""
        timestamp = datetime.utcnow()
        
        metrics = {
            'timestamp': timestamp,
            'system_info': self.get_system_info(),
            'cpu': self.get_cpu_metrics(),
            'memory': self.get_memory_metrics(),
            'disk': self.get_disk_metrics(),
            'network': self.get_network_metrics(),
            'processes': self.get_process_metrics()
        }
        
        # 存储历史数据
        for key, value in metrics.items():
            if key != 'timestamp' and isinstance(value, dict):
                self.metrics_history[key].append({
                    'timestamp': timestamp,
                    'data': value
                })
        
        return metrics
    
    def check_alerts(self, metrics: Dict[str, Any]) -> List[Dict[str, Any]]:
        """检查系统预警"""
        alerts = []
        
        try:
            # CPU使用率预警
            cpu_usage = metrics.get('cpu', {}).get('usage_percent', 0)
            if cpu_usage > self.alert_thresholds['cpu_usage']:
                alerts.append({
                    'type': 'cpu_high',
                    'level': 'warning' if cpu_usage < 95 else 'critical',
                    'message': f'CPU使用率过高: {cpu_usage}%',
                    'value': cpu_usage,
                    'threshold': self.alert_thresholds['cpu_usage']
                })
            
            # 内存使用率预警
            memory_usage = metrics.get('memory', {}).get('usage_percent', 0)
            if memory_usage > self.alert_thresholds['memory_usage']:
                alerts.append({
                    'type': 'memory_high',
                    'level': 'warning' if memory_usage < 95 else 'critical',
                    'message': f'内存使用率过高: {memory_usage}%',
                    'value': memory_usage,
                    'threshold': self.alert_thresholds['memory_usage']
                })
            
            # 磁盘使用率预警
            disk_usage = metrics.get('disk', {}).get('total_usage_percent', 0)
            if disk_usage > self.alert_thresholds['disk_usage']:
                alerts.append({
                    'type': 'disk_high',
                    'level': 'warning' if disk_usage < 95 else 'critical',
                    'message': f'磁盘使用率过高: {disk_usage}%',
                    'value': disk_usage,
                    'threshold': self.alert_thresholds['disk_usage']
                })
            
            # 负载平均值预警
            load_avg = metrics.get('cpu', {}).get('load_average_1m', 0)
            if load_avg > self.alert_thresholds['load_average']:
                alerts.append({
                    'type': 'load_high',
                    'level': 'warning' if load_avg < 10 else 'critical',
                    'message': f'系统负载过高: {load_avg}',
                    'value': load_avg,
                    'threshold': self.alert_thresholds['load_average']
                })
            
        except Exception as e:
            logger.error(f"检查系统预警失败: {e}")
        
        return alerts
    
    def get_metrics_history(self, metric_type: str, hours: int = 24) -> List[Dict[str, Any]]:
        """获取指标历史数据"""
        if metric_type not in self.metrics_history:
            return []
        
        cutoff_time = datetime.utcnow() - timedelta(hours=hours)
        
        return [
            item for item in self.metrics_history[metric_type]
            if item['timestamp'] >= cutoff_time
        ]
    
    def update_alert_thresholds(self, thresholds: Dict[str, float]):
        """更新预警阈值"""
        self.alert_thresholds.update(thresholds)


class ServiceHealthChecker:
    """服务健康检查器"""
    
    def __init__(self):
        self.services = {}
        self.check_results = {}
    
    def register_service(self, name: str, check_func, check_interval: int = 60, 
                        timeout: int = 10, **kwargs):
        """注册服务健康检查"""
        self.services[name] = {
            'check_func': check_func,
            'check_interval': check_interval,
            'timeout': timeout,
            'last_check': None,
            'kwargs': kwargs
        }
    
    def check_service(self, service_name: str) -> Dict[str, Any]:
        """检查单个服务健康状态"""
        if service_name not in self.services:
            return {
                'service_name': service_name,
                'status': 'unknown',
                'message': '服务未注册',
                'response_time': 0,
                'last_check': datetime.utcnow()
            }
        
        service = self.services[service_name]
        start_time = time.time()
        
        try:
            # 执行健康检查
            result = service['check_func'](**service['kwargs'])
            response_time = (time.time() - start_time) * 1000  # 转换为毫秒
            
            check_result = {
                'service_name': service_name,
                'status': 'healthy' if result else 'unhealthy',
                'message': '服务正常' if result else '服务异常',
                'response_time': round(response_time, 2),
                'last_check': datetime.utcnow(),
                'details': result if isinstance(result, dict) else {}
            }
            
        except Exception as e:
            response_time = (time.time() - start_time) * 1000
            check_result = {
                'service_name': service_name,
                'status': 'unhealthy',
                'message': f'健康检查失败: {str(e)}',
                'response_time': round(response_time, 2),
                'last_check': datetime.utcnow(),
                'error': str(e)
            }
        
        # 更新检查时间
        service['last_check'] = datetime.utcnow()
        self.check_results[service_name] = check_result
        
        return check_result
    
    def check_all_services(self) -> Dict[str, Any]:
        """检查所有服务健康状态"""
        results = {}
        overall_status = 'healthy'
        
        for service_name in self.services:
            result = self.check_service(service_name)
            results[service_name] = result
            
            if result['status'] == 'unhealthy':
                overall_status = 'unhealthy'
            elif result['status'] == 'unknown' and overall_status == 'healthy':
                overall_status = 'degraded'
        
        return {
            'overall_status': overall_status,
            'services': results,
            'last_updated': datetime.utcnow(),
            'total_services': len(self.services),
            'healthy_services': sum(1 for r in results.values() if r['status'] == 'healthy'),
            'unhealthy_services': sum(1 for r in results.values() if r['status'] == 'unhealthy')
        }


# 预定义的健康检查函数
def check_database_health(db_url: str) -> bool:
    """检查数据库健康状态"""
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(db_url)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as e:
        logger.error(f"数据库健康检查失败: {e}")
        return False


def check_redis_health(host: str = 'localhost', port: int = 6379) -> bool:
    """检查Redis健康状态"""
    try:
        import redis
        r = redis.Redis(host=host, port=port, socket_timeout=5)
        r.ping()
        return True
    except Exception as e:
        logger.error(f"Redis健康检查失败: {e}")
        return False


def check_http_endpoint(url: str, expected_status: int = 200, timeout: int = 10) -> bool:
    """检查HTTP端点健康状态"""
    try:
        import requests
        response = requests.get(url, timeout=timeout)
        return response.status_code == expected_status
    except Exception as e:
        logger.error(f"HTTP端点健康检查失败: {e}")
        return False


def check_port_open(host: str, port: int, timeout: int = 10) -> bool:
    """检查端口是否开放"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        result = sock.connect_ex((host, port))
        sock.close()
        return result == 0
    except Exception as e:
        logger.error(f"端口检查失败: {e}")
        return False


def check_disk_space(path: str, min_free_gb: float = 1.0) -> bool:
    """检查磁盘空间"""
    try:
        usage = psutil.disk_usage(path)
        free_gb = usage.free / 1024 / 1024 / 1024
        return free_gb >= min_free_gb
    except Exception as e:
        logger.error(f"磁盘空间检查失败: {e}")
        return False


def format_bytes(bytes_value: int) -> str:
    """格式化字节数"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_value < 1024.0:
            return f"{bytes_value:.1f} {unit}"
        bytes_value /= 1024.0
    return f"{bytes_value:.1f} PB"


def format_uptime(seconds: float) -> str:
    """格式化运行时间"""
    days = int(seconds // 86400)
    hours = int((seconds % 86400) // 3600)
    minutes = int((seconds % 3600) // 60)
    
    if days > 0:
        return f"{days}天 {hours}小时 {minutes}分钟"
    elif hours > 0:
        return f"{hours}小时 {minutes}分钟"
    else:
        return f"{minutes}分钟"


# 全局监控实例
system_monitor = SystemMonitor()
health_checker = ServiceHealthChecker()