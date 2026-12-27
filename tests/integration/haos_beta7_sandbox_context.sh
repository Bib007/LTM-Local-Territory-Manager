# Exact, additive context check for the disposable Beta 7 hosted upgrade only.
beta7_synthetic_upgrade_context() {
  [[ ${GITHUB_ACTIONS:-} == true &&
     ${RUNNER_ENVIRONMENT:-} == github-hosted &&
     ${GITHUB_EVENT_NAME:-} == push &&
     ${GITHUB_REPOSITORY:-} == Bib007/LTM-Local-Territory-Manager &&
     ${GITHUB_REF:-} == refs/heads/test/beta7-haos-upgrade-20261227 &&
     ${GITHUB_WORKFLOW_REF:-} == Bib007/LTM-Local-Territory-Manager/.github/workflows/beta7-haos-upgrade-test.yml@refs/heads/test/beta7-haos-upgrade-20261227 &&
     ${GITHUB_SHA:-} =~ ^[a-f0-9]{40}$ &&
     ${GITHUB_WORKFLOW_SHA:-} == "$GITHUB_SHA" &&
     $(git rev-parse HEAD) == "$GITHUB_SHA" &&
     ${LTM_ACTIVE_BETA4_EXPECTED_VERSIONS:-} == 2.0.0-beta.7/0.1.12 ]]
}
