"""Configuration loader.

R-12: the English site never links to Coupang. US affiliate links come only from
`AFFILIATE_US_*` env vars and are rendered together with the English disclosure.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit


TEMPLATE_PACK_URL = (
    "https://github.com/dream8837z/passive-income-microsaas-autopilot/releases/download/"
    "v1.0.0/WealthStack_Passive_Income_NNN_Pro_Pack_v1.zip"
)
BLOCKED_AFFILIATE_HOSTS = ("coupang.com", "coupa.ng", "iryan.kr", "tenping")


def resolve_standalone_domain(site_url: str, env: Mapping[str, str] | None = None) -> bool:
    """Return True when WealthStack runs on a standalone domain or STANDALONE_DOMAIN=true."""
    src = os.environ if env is None else env
    raw = src.get("STANDALONE_DOMAIN")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    host = (urlsplit(site_url).hostname or "").lower()
    return bool(host) and host != "dream8837z.github.io"


def us_affiliate_url(name: str) -> str:
    """Return `AFFILIATE_US_<name>` if set and not a blocked (Korean) network, else ""."""
    url = os.environ.get(f"AFFILIATE_US_{name}", "").strip()
    if not url.startswith("https://"):
        return ""
    if any(h in url.lower() for h in BLOCKED_AFFILIATE_HOSTS):
        return ""
    return url


@dataclass(frozen=True)
class SiteConfig:
    site_name: str
    site_url: str
    root_portal_url: str
    kr_hub_url: str
    adsense_client_id: str
    contact_email: str
    dry_run: bool
    dist_dir: Path
    data_dir: Path
    affiliate_hysa_url: str = ""
    affiliate_broker_url: str = ""
    affiliate_pod_url: str = ""
    affiliate_property_url: str = ""
    # Free CSV template download (GitHub release asset of this repository, not an affiliate link).
    template_pack_url: str = TEMPLATE_PACK_URL
    standalone_domain: bool | None = None

    @property
    def is_standalone(self) -> bool:
        if self.standalone_domain is not None:
            return self.standalone_domain
        return resolve_standalone_domain(self.site_url, {})

    @property
    def adsense_pub_id(self) -> str:
        cid = self.adsense_client_id.strip()
        if cid.startswith("ca-"):
            return cid[3:]
        return cid


def _load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        os.environ.setdefault(k, v)


def load_config(project_root: Path | None = None) -> SiteConfig:
    root = project_root or Path(__file__).resolve().parent.parent
    if not root.is_dir():
        root = Path.cwd()
    _load_dotenv(root / ".env")
    site_url = os.environ.get(
        "SITE_URL",
        "https://dream8837z.github.io/passive-income-microsaas-autopilot",
    ).rstrip("/")
    return SiteConfig(
        site_name=os.environ.get(
            "SITE_NAME",
            "WealthStack Studio — Free AI Micro-SaaS & Passive Income Calculators",
        ),
        site_url=site_url,
        root_portal_url=os.environ.get("ROOT_PORTAL_URL", "https://dream8837z.github.io/"),
        kr_hub_url=os.environ.get("KR_HUB_URL", "https://dream8837z.github.io/pseo-revenue-autopilot/"),
        adsense_client_id=os.environ.get("ADSENSE_CLIENT_ID", "ca-pub-9014872001634608"),
        contact_email=os.environ.get("CONTACT_EMAIL", "contact@wealthstack.studio"),
        dry_run=os.environ.get("DRY_RUN", "false").lower() == "true",
        dist_dir=root / "dist",
        data_dir=root / "data",
        affiliate_hysa_url=us_affiliate_url("HYSA"),
        affiliate_broker_url=us_affiliate_url("BROKER"),
        affiliate_pod_url=us_affiliate_url("POD"),
        affiliate_property_url=us_affiliate_url("PROPERTY"),
        template_pack_url=os.environ.get("TEMPLATE_PACK_URL", "").strip() or TEMPLATE_PACK_URL,
        standalone_domain=resolve_standalone_domain(site_url),
    )
