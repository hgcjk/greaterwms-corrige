import secrets
from datetime import timedelta
from django.conf import settings
from django.db import models
from django.utils import timezone


class Users(models.Model):
    user_id = models.IntegerField(default=0, verbose_name="Admin ID")
    name = models.CharField(max_length=80, verbose_name='Staff Name')
    vip = models.BigIntegerField(default=1, verbose_name='VIP Level')
    openid = models.CharField(max_length=100, verbose_name='OPENID')
    appid = models.CharField(max_length=100, verbose_name='APPID')
    is_delete = models.BooleanField(default=False, verbose_name='Delete Label')
    developer = models.BooleanField(default=True, verbose_name='Developer Label')
    t_code = models.CharField(max_length=100, verbose_name='Transaction Code')
    ip = models.CharField(max_length=100, verbose_name='Register IP')
    vip_time = models.DateTimeField(auto_now_add=True)
    link_to = models.BooleanField(default=False, verbose_name='Link To')
    link_to_id = models.BigIntegerField(default=0, verbose_name='Link To ID')
    avatar = models.CharField(max_length=100, default='/static/img/user.jpg', verbose_name='Staff Avatar')
    create_time = models.DateTimeField(auto_now_add=True, verbose_name='Create Time')
    update_time = models.DateTimeField(auto_now=True, verbose_name='Update Time')

    class Meta:
        db_table = 'user_profile'
        verbose_name = 'User Profile'
        verbose_name_plural = "User Profile"
        ordering = ['-id']


class SessionToken(models.Model):
    token_key = models.CharField(max_length=128, unique=True, db_index=True, verbose_name='Session Token')
    openid = models.CharField(max_length=100, db_index=True, verbose_name='OPENID')
    staff_id = models.BigIntegerField(default=0, verbose_name='Bound Staff ID')
    expires_at = models.DateTimeField(verbose_name='Expires At')
    is_revoked = models.BooleanField(default=False, verbose_name='Revoked Label')
    create_time = models.DateTimeField(auto_now_add=True, verbose_name='Create Time')

    class Meta:
        db_table = 'user_session_token'
        verbose_name = 'User Session Token'
        verbose_name_plural = 'User Session Tokens'
        ordering = ['-id']

    @classmethod
    def issue(cls, openid, staff_id, ttl_seconds=None):
        ttl = ttl_seconds if ttl_seconds is not None else getattr(settings, 'SESSION_TOKEN_TTL_SECONDS', 86400)
        key = 'st_' + secrets.token_urlsafe(32)
        expires_at = timezone.now() + timedelta(seconds=ttl)
        return cls.objects.create(
            token_key=key,
            openid=str(openid),
            staff_id=int(staff_id),
            expires_at=expires_at,
            is_revoked=False,
        )

    def is_valid(self):
        return (not self.is_revoked) and (self.expires_at > timezone.now())
