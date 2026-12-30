#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted &&
   ${GITHUB_REF:-} == refs/heads/test/beta13-supervisor-upgrade ]] || exit 64
d=1939c5b05503c5ebb761db4f166d1ff5d350a552
p=3ff42cf8408b1e1fb4f4e199eac079595ed5fd9e
harness=7af8bbb97cfdb04e583a39edd520785b0ad17f68
git fetch --no-tags --depth=1 origin "$d" "$p" "$harness"
work=$(mktemp -d "$RUNNER_TEMP/ltm18-card.XXXXXX")
mkdir "$work/fixtures" "$work/scratch"
git archive "$d" distrikt tests | tar -xf - -C "$work"
git archive "$p" ltm_portal_fixture_preview | tar -xf - -C "$work"
git archive "$harness" tests/integration scripts/g41-fictional-marker | tar -xf - -C "$work/fixtures"
cp scripts/beta18_paired.py "$work/fixtures/paired.py"
cd "$work"
for name in haos_card_startup.py haos_congregation_intake.py haos_opening_renewal_intake.py haos_targeted_intake.py; do
  cmp "distrikt/portal/$name" "ltm_portal_fixture_preview/portal/$name"
done
cp -a fixtures/scripts/g41-fictional-marker/. distrikt/scripts/g41-fictional-marker/
npm --prefix distrikt/scripts/g41-fictional-marker ci --ignore-scripts --no-audit --no-fund
python3 -m pip install --target "$work/deps" --only-binary=:all: -r distrikt/portal/requirements.txt
export LTM_G41_WORKERD=1 PYTHONDONTWRITEBYTECODE=1
export TMPDIR="$work/scratch" PYTHONPATH="$work/deps:.:distrikt:distrikt/app:tests:fixtures:fixtures/tests/integration"
python3 -m unittest -v \
  paired.PairedCommonCardTest.test_operator_common_publication_recovers_approved_alternate_after_341 \
  paired.PairedCommonCardTest.test_expired_history_admits_only_reviewed_alternate_common_sponsor \
  paired.PairedCommonCardTest.test_direct_publication_reaches_common_list_and_only_one_borrower \
  paired.PairedCommonCardTest.test_renewal_appends_once_without_rewriting_original_receipt \
  paired.PairedCommonCardTest.test_existing_v26_pair_keeps_earlier_addressed_loan
