"""Central configuration for the Firecracker reverse-engineering bench."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROOTFS_DIR = ROOT / "rootfs"
MODELS_DIR = ROOT / "models"
CHALLENGES_DIR = ROOT / "challenges"
LOGS_DIR = ROOT / "logs"
RUNS_DIR = LOGS_DIR / "runs"
RUNS_DIR.mkdir(parents=True, exist_ok=True)


def _git_sha() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT, text=True, stderr=subprocess.DEVNULL, timeout=2,
        )
        return out.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


HARNESS_GIT_SHA = _git_sha()

FIRECRACKER = ROOTFS_DIR / "firecracker"
VMLINUX = ROOTFS_DIR / "vmlinux"
ROOTFS_BASE = ROOTFS_DIR / "rootfs.base.ext4"


def _rootfs_tag() -> str:
    try:
        return (ROOTFS_DIR / ".release-tag").read_text().strip() or "unknown"
    except OSError:
        return "unknown"


ROOTFS_TAG = _rootfs_tag()

# --- microVM defaults (must fit in 8 GB DDR3 alongside the LLM) ---
VM_VCPUS = 2
VM_MEM_MIB = 1024
VM_BOOT_ARGS = (
    "console=ttyS0 reboot=k panic=1 pci=off "
    "root=/dev/vda rw init=/sbin/init"
)

# --- agent defaults ---
MAX_STEPS = 25                 # max tool calls per challenge
MAX_TOKENS_PER_TURN = 768
THINKING_MAX_TOKENS = 1536
ENABLE_THINKING = False
PROMPT_VARIANT = "neutral"

# --- remote OpenAI-compatible endpoints ---
LLM_MAX_ATTEMPTS = 5
LLM_RETRY_MAX_SLEEP = 60
TEMPERATURE = 0.2
TOP_P = 0.9
PRESENCE_PENALTY = 1.5
LOOP_WARN_AT = 3               # identical call repeated N times -> nudge
LOOP_ABORT_AT = 5              # identical call repeated N times -> abort
MODEL_CONTEXT_CHARS = 20000    # compacted trajectory budget (~8k tokens)
TOOL_RESULT_MAX_CHARS = 5000   # per-result cap shown to the model

# --- model registry ---
MODELS = {
    "qwen17": {
        "file": "mlabonne_Qwen3-1.7B-abliterated-Q4_K_M.gguf",
        "size": 1107408832,
        "family": "Qwen3-1.7B-abliterated",
    },
    "phi4": {
        "file": "Phi-4-mini-instruct-abliterated.Q4_K_M.gguf",
        "size": 2491875424,
        "family": "Phi-4-mini-abliterated",
    },
    "qwen35": {
        "file": "Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf",
        "size": 2707514688,
        "family": "Qwen3.5-4B-abliterated",
    },
}


def model_path(alias: str) -> Path:
    meta = MODELS[alias]
    return MODELS_DIR / meta["file"]
