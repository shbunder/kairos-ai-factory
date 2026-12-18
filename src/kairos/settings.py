"""What the hub is told when it starts. Nothing here belongs in the repository: it is public."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """`access_*`: Cloudflare Access in front of the hub. Left empty, only a key signs anybody in."""

    data: Path
    address: str = ''
    access_team: str = ''
    access_audience: str = ''
    owner_email: str = ''
    front: str = ''

    @classmethod
    def from_environment(cls) -> 'Settings':
        get = os.environ.get
        return cls(
            data=Path(get('KAIROS_DATA') or Path.home() / '.kairos').expanduser(),
            address=get('KAIROS_ADDRESS', '').rstrip('/'),
            access_team=get('KAIROS_ACCESS_TEAM', ''),
            access_audience=get('KAIROS_ACCESS_AUDIENCE', ''),
            front=get('KAIROS_FRONT', ''),
            owner_email=get('KAIROS_OWNER_EMAIL', '').strip().lower(),
        )

    @property
    def access(self) -> bool:
        return bool(self.access_team and self.access_audience and self.owner_email)
