"""Run tests from the project root."""
import subprocess
import sys

result = subprocess.run(
    [sys.executable, "-m", "pytest", "tests/", "-v"],
    capture_output=True,
    text=True,
    cwd=r"C:\Users\ADS-Admin\AppData\Local\Temp\build-roche_integrations_api",
)
print(result.stdout)
print(result.stderr, file=sys.stderr)
sys.exit(result.returncode)
