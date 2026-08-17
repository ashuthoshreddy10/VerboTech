try:
    from celery import Celery
    import os

    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    celery_app = Celery(
        "verbo_workers",
        broker=redis_url,
        backend=redis_url,
        include=["workers.tasks"]
    )

    celery_app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
    )
except ImportError:
    class DummyCeleryApp:
        def task(self, *args, **kwargs):
            def decorator(func):
                func.delay = func
                return func
            return decorator
    celery_app = DummyCeleryApp()
