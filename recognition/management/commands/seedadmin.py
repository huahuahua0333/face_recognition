"""创建默认管理员：admin / admin123（已存在则跳过）。

用法：python manage.py seedadmin
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "创建默认管理员账号 admin / admin123"

    def handle(self, *args, **options):
        User = get_user_model()
        if User.objects.filter(username="admin").exists():
            self.stdout.write("管理员 admin 已存在，跳过。")
            return
        User.objects.create_superuser(username="admin", email="admin@example.com", password="admin123")
        self.stdout.write(self.style.SUCCESS("已创建默认管理员：账号 admin，密码 admin123（请及时修改）。"))
