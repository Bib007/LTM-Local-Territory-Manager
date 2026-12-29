"""Normal Desktop Beta: empty install or a protected prior profile."""
from pathlib import Path
import sys

# Python isolated mode ignores PYTHONPATH. Import only the immutable app image.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paired_runtime import (_prepare_fresh_boot, _prepare_paired_existing_boot, _supervisor_options,
                            launch, normal_empty_password, normal_empty_profile, UID)


NORMAL_DESKTOP_VERSION = "2.0.0-beta.17"


def main():
    if len(sys.argv) != 1:
        raise SystemExit(78)
    volume = Path("/data")
    stage = "supervisor-options"
    try:
        # Default remains the same protected and already tested preparation.
        # This explicit parallel path never manufactures an old CI receipt.
        options = _supervisor_options(volume)
        operator_root = None
        empty = False
        if options.get("operator_fictional_beta10_import") is True:
            if options.get("congregation_peer_transport") is not True:
                raise ValueError("Enable the normal paired runtime in the fictional Beta configuration")
            stage = "existing-profile-proof"
            from operator_legacy_import import operator_workspace
            revision = (Path(__file__).resolve().parent / "source-commit.txt").read_text(
                encoding="ascii").strip()
            sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))
            operator_root = operator_workspace(volume, options.get("operator_beta10_record_sha256"),
                                               revision=revision, version=NORMAL_DESKTOP_VERSION, uid=UID)
        elif not ((volume / "fictional-beta10-proof.json").is_file()
                  or (volume / "ltm-deployment/paired-existing-profile.json").is_file()):
            empty = normal_empty_profile(volume)
            if not empty:
                raise SystemExit("Private Desktop Beta refused: no approved fictional profile. "
                                 "Preserve the old Beta 10 data before preparing the operator import.")
            stage = "empty-profile-password"
            normal_empty_password(options)
        stage = "empty-profile-preparation" if empty else "paired-profile-preparation"
        options = _prepare_fresh_boot(volume) if empty else _prepare_paired_existing_boot(volume)
        stage = "desktop-runtime-start"
        launch(volume, options=options, normal_private_beta=True, operator_root=operator_root,
               expected_normal_version=NORMAL_DESKTOP_VERSION, normal_empty=empty)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError):
        # Fixed stage labels aid recovery without exposing paths, proofs or checksums.
        raise SystemExit(
            f"Private Desktop Beta needs its approved fictional profile and backup. Startup stage: {stage}."
        ) from None


if __name__ == "__main__":
    main()
