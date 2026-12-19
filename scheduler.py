"""
Trình quản lý Hẹn giờ (Scheduler) sử dụng APScheduler
Hỗ trợ đặt lịch theo giờ cố định hàng ngày (vd: 08:30, 11:45, 19:30) hoặc hẹn sau bao nhiêu phút
"""

import asyncio
import datetime
from typing import Callable, List, Optional
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

class TaskScheduler:
    def __init__(self):
        self.scheduler = AsyncIOScheduler()
        self.scheduler.start()
        self.active_jobs = []

    def schedule_daily(self, time_str: str, job_func: Callable, job_args: list = None, job_id: str = None):
        """
        Lên lịch chạy lặp lại hàng ngày vào một khung giờ cụ thể (vd: "08:30" hoặc "19:00")
        """
        hour, minute = map(int, time_str.split(":"))
        trigger = CronTrigger(hour=hour, minute=minute)
        
        job = self.scheduler.add_job(
            job_func,
            trigger=trigger,
            args=job_args or [],
            id=job_id,
            replace_existing=True
        )
        self.active_jobs.append({
            "id": job.id,
            "type": "daily",
            "time": time_str,
            "next_run": str(job.next_run_time) if job.next_run_time else "Chưa xác định"
        })
        return job

    def schedule_once(self, run_datetime: datetime.datetime, job_func: Callable, job_args: list = None, job_id: str = None):
        """
        Lên lịch chạy một lần vào thời điểm xác định
        """
        trigger = DateTrigger(run_date=run_datetime)
        job = self.scheduler.add_job(
            job_func,
            trigger=trigger,
            args=job_args or [],
            id=job_id,
            replace_existing=True
        )
        self.active_jobs.append({
            "id": job.id,
            "type": "once",
            "time": run_datetime.strftime("%Y-%m-%d %H:%M:%S"),
            "next_run": str(job.next_run_time) if job.next_run_time else "Chưa xác định"
        })
        return job

    def cancel_job(self, job_id: str):
        """Hủy một lịch hẹn"""
        try:
            self.scheduler.remove_job(job_id)
            self.active_jobs = [j for j in self.active_jobs if j["id"] != job_id]
            return True
        except Exception:
            return False

    def get_jobs(self):
        """Lấy danh sách các lịch hẹn đang kích hoạt"""
        jobs_info = []
        for j in self.scheduler.get_jobs():
            jobs_info.append({
                "id": j.id,
                "name": j.name,
                "next_run": j.next_run_time.strftime("%H:%M:%S %d/%m/%Y") if j.next_run_time else "Đã hoàn thành"
            })
        return jobs_info
