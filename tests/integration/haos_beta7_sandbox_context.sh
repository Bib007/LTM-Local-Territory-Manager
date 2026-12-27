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
     ${LTM_ACTIVE_BETA4_EXPECTED_VERSIONS:-} == 2.0.0-beta.7/2.0.0-beta.7 ]]
}

# First pairing is a separate, explicitly selected test of fictional data.
beta7_synthetic_first_pair_context() {
  beta7_synthetic_upgrade_context &&
    [[ ${LTM_BETA7_FIRST_PAIR_ONLY:-} == 1 &&
       $(git log -1 --format=%s) == '[supervisor-ci] normal-journey f31-first-pairing desktop-witness portal-inputs beta7-setup-only' ]]
}

# Scope the published Portal Store check to its own exact synthetic subject.
beta7_synthetic_portal_store_context() {
  beta7_synthetic_upgrade_context &&
    [[ $(git log -1 --format=%s) == '[supervisor-ci] beta7 portal-store-upgrade from-published-0.1.11' ]]
}
