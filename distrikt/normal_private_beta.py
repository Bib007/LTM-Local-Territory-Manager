"""Normal, manually staged Desktop Beta for an approved fictional same-app profile."""
from pathlib import Path
import sys

# Python isolated mode ignores PYTHONPATH. Import only the immutable app image.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paired_runtime import _prepare_paired_existing_boot, launch


def main():
    if len(sys.argv) != 1:
        raise SystemExit(78)
    volume = Path("/data")
    try:
        # Keep the existing safe admission: explicit Beta 10 cold backup,
        # exact candidate, owned volume, and durable profile activation.
        # Neither an empty volume nor an ordinary profile is auto-adopted.
        if (not (volume / "fictional-beta10-proof.json").is_file()
                and not (volume / "ltm-deployment/paired-existing-profile.json").is_file()):
            raise SystemExit("Private Desktop Beta refused: approved fictional backup is missing.")
        options = _prepare_paired_existing_boot(volume)
        launch(volume, options=options, normal_private_beta=True)
    except (ValueError, TypeError, KeyError, OSError):
        raise SystemExit("Private Desktop Beta needs its approved fictional profile and backup.") from None


if __name__ == "__main__":
    main()
