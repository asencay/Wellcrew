"""Sağlık verisi MCP sunucusu.

MCP (Model Context Protocol): ajanların araçlara (tools) standart bir yolla erişmesini sağlayan
protokol. Bu sunucu ayrı bir program olarak çalışır; ajanlar ona "log_workout" gibi araç
çağrıları gönderir. Çalıştırma: python -m wellcrew.mcp_servers.health_server

Kural: sunucu veriyi dışarı göndermez; sadece bu bilgisayardaki veritabanını okur ve yazar.
"""
from mcp.server.fastmcp import FastMCP

from wellcrew.mcp_servers import per_user, setup_process
from wellcrew.services import health

mcp = FastMCP("wellcrew-health", log_level="WARNING")
TOOLS = {}          # aynı fonksiyonlar, MCP'siz doğrudan çağrı için (testler)


def tool(fn):
    TOOLS[fn.__name__] = fn
    mcp.tool()(per_user(fn))          # MCP üzerinden gelen çağrı, _meta'daki kullanıcının veritabanında çalışır
    return fn


@tool
def log_workout(date: str, name: str, weight_kg: float | None = None, sets: int | None = None,
                reps: int | None = None, duration_min: float | None = None,
                distance_km: float | None = None, source: str = "chat") -> dict:
    """Bir antrenman hareketini kaydeder. date: YYYY-MM-DD."""
    return health.log_workout(date, name, weight_kg, sets, reps, duration_min, distance_km, source)


@tool
def log_meal(date: str, name: str, meal: str | None = None, amount: float | None = None,
             unit: str | None = None, kcal: float | None = None, protein_g: float | None = None,
             source: str = "chat") -> dict:
    """Bir yiyecek ya da içeceği kaydeder. meal: breakfast, lunch, dinner, snack."""
    return health.log_meal(date, meal, name, amount, unit, kcal, protein_g, source)


@tool
def get_metrics(start: str, end: str) -> dict:
    """Günlük ölçümler: uyku saati ve evreleri, HRV, dinlenik nabız, adım, aktif kalori, egzersiz dakikası,
    mesafe (km), VO2max ve kilo; telefon gönderiyorsa yürüme nabzı, solunum hızı, kardiyo toparlanma, vücut yağı (%),
    çıkılan kat, ayakta kalma ve farkındalık dakikaları."""
    return {"items": health.get_metrics(start, end)}


@tool
def get_workouts(start: str, end: str) -> dict:
    """Tarih aralığındaki antrenman kayıtları."""
    return {"items": health.get_workouts(start, end)}


@tool
def get_meals(start: str, end: str) -> dict:
    """Tarih aralığındaki öğün kayıtları."""
    return {"items": health.get_meals(start, end)}


@tool
def get_checkin(day: str) -> dict:
    """O günün kısa durum bildirimi (kas ağrısı, stres, ruh hâli; 1-5)."""
    return {"checkin": health.get_checkin(day)}


@tool
def save_checkin(day: str, soreness: int | None = None, stress: int | None = None,
                 mood: int | None = None, note: str = "") -> dict:
    """Günün durum bildirimini kaydeder."""
    return health.save_checkin(day, soreness, stress, mood, note)


@tool
def last_performance(exercise: str) -> dict:
    """Bir hareketin en son ağırlıklı kaydı (ilerleme hesabı için)."""
    return {"last": health.last_performance(exercise)}


@tool
def weekly_summary(end_date: str, days: int = 7) -> dict:
    """Son günlerin özeti: antrenman günü, kardiyo dakikası, hacim, uyku, HRV, nabız, kalori, protein."""
    return health.weekly_summary(end_date, days)


@tool
def get_profile() -> dict:
    """Kullanıcının profili (yaş, boy, kilo, hedef, antrenman günü, ekipman)."""
    return health.get_profile()


def main():
    setup_process()
    mcp.run()          # stdio: standart giriş/çıkış üzerinden konuşur


if __name__ == "__main__":
    main()
