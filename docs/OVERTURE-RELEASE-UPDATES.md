# Overture release maintenance

LTM's approved release is pinned by `REVIEWED_RELEASE` in
`distrikt/app/overture_licenses.py`. The official STAC catalog's `latest`
property is used for discovery only. It never controls production downloads.

## Automated review

The Overture release review workflow checks the official catalog weekly
(Monday, UTC). Scheduled workflows operate on the repository default branch;
the automatic schedule becomes active after this workflow reaches that branch.
It also runs on relevant development pushes and can be manually dispatched
once available on the default branch. Manual dispatch can force a sample audit.

When a new release appears, the workflow audits a small fixed public area for
every approved dataset and records counts, expected and unknown source/license
combinations, and format rejections. No address strings or user data are
included in the report. It opens a review issue for new releases on scheduled
or manually dispatched runs. Repeated discovery does not intentionally create
another issue for the same version. Sample failure does not authorize an update.
Source/license metadata is not itself a legal determination.

## Approval process

1. Read official release and schema notes, inspect the audit artifact, and
   resolve all flagged or unavailable samples. Verify original publisher terms,
   redistribution/attribution and clean-print restrictions for any new or
   changed dataset. A positive sample is not proof of national coverage.
2. Update the exact country/dataset/license registry and its version if policy
   changes. Add a public sample for every new registry key. Unknown or mixed
   unapproved provenance remains excluded.
3. Change the pinned `REVIEWED_RELEASE` only in a reviewed development commit.
   Run regression and native preview tests using fictional records. Preserve
   original source metadata on existing addresses. Keep the existing manual
   review for changed identities, and never retire an address from absence.
4. Once the verified app update is installed, the existing Home Assistant
   scheduler sees the new release, discards an incompatible scan checkpoint,
   and performs a new bounded review of the saved district. Do not merge or
   publish Stable without the existing release gates.

A catalog/network failure is a review failure, not a reason to fall back to
unverified data. The currently pinned release may eventually be withdrawn by
the provider; retain local addresses and prioritize an approved update in that
case. No automatic app release, external country enablement or silent license
approval is part of this workflow.
