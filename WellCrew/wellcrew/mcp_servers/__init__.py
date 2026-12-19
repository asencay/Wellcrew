"""Kendi MCP sunucularımız: sağlık verisi ve takvim.

Birden çok kullanıcı: web sunucusu giriş açıkken her araç çağrısına, çağrının hangi kullanıcı için yapıldığını
MCP isteğinin _meta alanında ekler (USER_KEY). Sunucu o çağrıyı o kullanıcının veritabanında çalıştırır. Bu
alan ajanların gördüğü araç tanımında yoktur; yalnız WellCrew'un kendisi doldurur.
"""
import functools
import inspect
import os
from pathlib import Path

from wellcrew import config

USER_KEY = "wellcrew_user"


def setup_process():
    """Sunucu süreci açılırken: web sunucusu giriş açıkken WELLCREW_REQUIRE_USER=1 ile başlatır; o zaman
    kullanıcısı belli olmayan bir çağrı paylaşılan veritabanına yazamaz, hata verir."""
    config.REQUIRE_USER = os.getenv("WELLCREW_REQUIRE_USER") == "1"
    if not config.REQUIRE_USER:
        from wellcrew import db
        db.init_db()


def _folder_from(ctx) -> Path | None:
    meta = getattr(getattr(ctx, "request_context", None), "meta", None) if ctx is not None else None
    raw = getattr(meta, USER_KEY, None) if meta is not None else None
    if not raw:
        return None
    folder = Path(raw).resolve()
    if not folder.is_relative_to(config.users_dir().resolve()):     # yalnız kullanıcı klasörleri
        raise ValueError("Geçersiz kullanıcı klasörü.")
    return folder


def per_user(fn):
    """Araç fonksiyonunu, çağrının _meta alanındaki kullanıcının klasöründe çalışacak şekilde sarar. FastMCP
    Context türündeki parametreyi araç tanımına koymaz; ajanlar yalnız fonksiyonun kendi parametrelerini görür."""
    from mcp.server.fastmcp import Context
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args, wc_ctx: Context = None, **kwargs):
        folder = _folder_from(wc_ctx)
        if folder is None:
            return fn(*args, **kwargs)
        with config.as_user(folder):
            return fn(*args, **kwargs)

    ctx_param = inspect.Parameter("wc_ctx", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=Context)
    wrapper.__signature__ = sig.replace(parameters=[*sig.parameters.values(), ctx_param])
    wrapper.__annotations__ = {**getattr(fn, "__annotations__", {}), "wc_ctx": Context}
    return wrapper
