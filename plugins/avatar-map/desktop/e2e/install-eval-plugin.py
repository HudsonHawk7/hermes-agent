"""Install the worktree avatar-map package into an eval profile. Never the live profile."""
import sys
from pathlib import Path

media = Path(sys.argv[1])
target = Path(sys.argv[2])
sys.path.insert(0, str(media))
from install import install_package

installed = install_package(media / "avatar_map", target)
print(f"installed {installed}")
