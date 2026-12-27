"""Privacy-preserving audience tracking without cookies or persistent ids."""

import hashlib
import hmac
import ipaddress
import re
from datetime import timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from .models import DailyAudience, DailyVisitor

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
PUBLIC_PAGE_PATH = re.compile(r"^/(?:produto/[^/]+/?)?$")
BOT_USER_AGENT = re.compile(
    r"(?:bot|crawler|spider|slurp|bingpreview|facebookexternalhit|twitterbot|"
    r"linkedinbot|whatsapp|telegrambot|discordbot|headlesschrome|puppeteer|"
    r"playwright|curl/|wget/|python-requests|httpx|go-http-client|node-fetch|"
    r"axios|libwww-perl|postmanruntime)",
    re.IGNORECASE,
)
PRUNE_CACHE_KEY = "analytics:audience:pruned"


def local_day(now=None):
    current = now or timezone.now()
    if timezone.is_naive(current):
        current = timezone.make_aware(current)
    return current.astimezone(SAO_PAULO).date()


def _parse_ip(value):
    if not value:
        return None
    try:
        return ipaddress.ip_address(str(value).strip())
    except ValueError:
        return None


def client_ip(request):
    """Return the canonical client IP without trusting unconfigured proxies."""
    remote = _parse_ip(request.META.get("REMOTE_ADDR"))
    trusted = max(
        0, int(getattr(settings, "AUDIENCE_TRUSTED_PROXY_COUNT", 0) or 0)
    )
    if trusted == 0:
        return str(remote) if remote is not None else None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    chain = [part.strip() for part in forwarded.split(",") if part.strip()]
    if len(chain) < trusted:
        return None
    parsed = _parse_ip(chain[-trusted])
    return str(parsed) if parsed is not None else None


def is_internal_ip(ip):
    if not ip:
        return False
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return True
    for raw in getattr(settings, "AUDIENCE_INTERNAL_IPS", []) or []:
        try:
            network = ipaddress.ip_network(str(raw).strip(), strict=False)
        except ValueError:
            continue
        if address.version == network.version and address in network:
            return True
    return False


def is_bot(user_agent):
    if not isinstance(user_agent, str) or not user_agent.strip():
        return True
    return bool(BOT_USER_AGENT.search(user_agent))


def is_public_referer(request):
    referer = request.META.get("HTTP_REFERER", "")
    if not referer:
        return False
    try:
        parsed = urlsplit(referer)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if parsed.netloc.lower() != request.get_host().lower():
        return False
    path = parsed.path or "/"
    return bool(PUBLIC_PAGE_PATH.fullmatch(path))


def _secret_bytes():
    secret = getattr(settings, "AUDIENCE_HMAC_SECRET", "") or settings.SECRET_KEY
    return str(secret).encode("utf-8")


def _daily_key(day):
    return hmac.new(
        _secret_bytes(),
        b"amante-picanha:audience-day:" + day.isoformat().encode("ascii"),
        hashlib.sha256,
    ).digest()


def visitor_digest(ip, day):
    """Daily-rotating HMAC digest; never exposes the raw signal."""
    return hmac.new(
        _daily_key(day),
        str(ip).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def rate_limited(ip, day, *, now=None):
    current = now or timezone.now()
    bucket = int(current.timestamp() // 60)
    key = f"analytics:audience:rate:{visitor_digest(ip, day)}:{bucket}"
    limit = max(
        1, int(getattr(settings, "AUDIENCE_RATE_LIMIT_PER_MINUTE", 30) or 30)
    )
    if cache.add(key, 1, timeout=120):
        return False
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=120)
        return False
    return count > limit


def prune_audience_data(*, now=None):
    """Keep ephemeral identifiers and daily aggregates for a short period."""
    current = now or timezone.now()
    if timezone.is_naive(current):
        current = timezone.make_aware(current)
    hours = max(
        1, int(getattr(settings, "AUDIENCE_VISITOR_RETENTION_HOURS", 48) or 48)
    )
    days = max(
        1, int(getattr(settings, "AUDIENCE_AGGREGATE_RETENTION_DAYS", 180) or 180)
    )
    DailyVisitor.objects.filter(
        last_seen_at__lt=current - timedelta(hours=hours)
    ).delete()
    cutoff = local_day(current) - timedelta(days=days - 1)
    DailyAudience.objects.filter(day__lt=cutoff).delete()


def _maybe_prune(now):
    if cache.add(PRUNE_CACHE_KEY, True, timeout=3600):
        prune_audience_data(now=now)


def record_visit(request, *, now=None):
    """Record one public visit at most; repeated beacons are deduplicated."""
    current = now or timezone.now()
    if timezone.is_naive(current):
        current = timezone.make_aware(current)
    ip = client_ip(request)
    if ip is None:
        return False
    day = local_day(current)
    today_digest = visitor_digest(ip, day)
    yesterday_digest = visitor_digest(ip, day - timedelta(days=1))
    inactivity = timedelta(
        minutes=max(
            1,
            int(
                getattr(
                    settings, "AUDIENCE_SESSION_INACTIVITY_MINUTES", 30
                )
                or 30
            ),
        )
    )
    with transaction.atomic():
        previous = (
            DailyVisitor.objects.select_for_update()
            .filter(digest__in=(today_digest, yesterday_digest))
            .order_by("-last_seen_at")
            .first()
        )
        new_visit = (
            previous is None
            or previous.last_seen_at <= current - inactivity
        )
        today_row = (
            DailyVisitor.objects.select_for_update()
            .filter(day=day, digest=today_digest)
            .first()
        )
        new_unique = False
        if today_row is None:
            try:
                with transaction.atomic():
                    DailyVisitor.objects.create(
                        day=day,
                        digest=today_digest,
                        last_seen_at=current,
                    )
                new_unique = True
            except IntegrityError:
                DailyVisitor.objects.filter(
                    day=day, digest=today_digest
                ).update(last_seen_at=current)
                # Another concurrent request already created this visitor-day
                # and counted the session; do not double-count here.
                new_unique = False
                new_visit = False
        else:
            today_row.last_seen_at = current
            today_row.save(update_fields=["last_seen_at"])

        audience, _created = DailyAudience.objects.get_or_create(day=day)
        updates = {"updated_at": current}
        if new_visit:
            updates["visits"] = F("visits") + 1
        if new_unique:
            updates["estimated_daily_unique_visitors"] = (
                F("estimated_daily_unique_visitors") + 1
            )
        DailyAudience.objects.filter(pk=audience.pk).update(**updates)
    _maybe_prune(current)
    return True
