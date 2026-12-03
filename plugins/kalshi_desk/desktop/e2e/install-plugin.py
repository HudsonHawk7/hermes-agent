"""Install one hermes-force-media package into a sandbox HERMES_HOME, in its deployed shape. Never a live profile.

    python install-plugin.py <media root> <package folder> <target plugin folder>
"""
import sys
from pathlib import Path

media = Path(sys.argv[1])
package = sys.argv[2]
target = Path(sys.argv[3])
sys.path.insert(0, str(media))
from install import install_package  # noqa: E402

installed = install_package(media / package, target)
print(f"installed {installed}")
