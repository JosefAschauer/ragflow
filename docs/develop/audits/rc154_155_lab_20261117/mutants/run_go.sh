#!/usr/bin/env bash
# Unit 4 Go mutants of the unit tier and the embedded-NATS integration pins: one line per mutant,
# "<name> <file> <pkg> <-run>"; the spec is specs/<name>.{old,new}. Run from anywhere; see gomut.sh for the
# environment. Every mutant was KILLED on 2026-11-17 (lab/u4-enrich).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
F=internal/ingestion/forkrun S=internal/ingestion/service X=internal/ingestion/forkindex V=internal/visioncanonical
FR=./internal/ingestion/forkrun/ SV=./internal/ingestion/service/ FX=./internal/ingestion/forkindex/ VC=./internal/visioncanonical/
while read -r name file pkg run; do
  [ -z "$name" ] && continue
  "$HERE/gomut.sh" "$name" "$file" "$name" "$pkg" "$run"
done <<EOF
m14 $V/enrich.go $VC TestEnrichResourceWireGolden|TestEnrichResultValidation
m15 $X/resource.go $FX TestEnrichResource
m15b $X/resource.go $FX TestEnrichResource
m16 $X/enrichment.go $FX TestEnrichResource
p16 $X/gateway.go $FX TestEnrichResourceRouteRefusals
m17 $X/visiongateway.go $FX TestEnrichObjectReads
g1 $F/enrich_failure.go $FR TestClassifyEnrichment
g2 $F/enrich_failure.go $FR TestClassifyEnrichment
g3 $F/enrich_failure.go $FR TestClassifyEnrichment
g4 $F/enrich_failure.go $FR TestClassifyEnrichment
g5 $F/enrich_failure.go $FR TestClassifyEnrichment
g6 $F/enrich_failure.go $FR TestClassifyEnrichment
g7 $F/enrich_failure.go $FR TestClassifyEnrichment
g8 $F/enrich_failure.go $FR TestClassifyEnrichment
g9 $F/enrich_failure.go $FR TestClassifyEnrichment
c22 $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c23 $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c24 $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c25 $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c26 $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c27 $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c29a $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c29b $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c29c $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c29d $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c30 $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c21 $F/enrichment_run.go $FR TestEnrichment(Claim|Finish|HandBack)
c25b $F/enrich_failure.go $FR TestPrepareEnrichDeclaresEveryResource
c47 $F/enrichment_run.go $FR TestEnrichmentHandBack
c31 $F/enrichment.go $FR TestEnrichment(Sweep|Release)
c24s $F/enrichment.go $FR TestEnrichment(Sweep|Release)
c45 $F/enrichment.go $FR TestEnrichmentVerdictEncoding
c32 $F/enrichment_hold.go $FR TestEnrichment(Release|TwoOpen)
r21 $F/enrichment_hold.go $FR TestEnrichment(Release|TwoOpen)
c33 $F/enrichment_hold.go $FR TestEnrichment(Release|TwoOpen)
r25 $F/enrichment.go $FR TestEnrichmentClaimCountsExecutions
r6both $F/enrichment_run.go $FR TestEnrichmentRowScope
ci $F/enrichment_run.go $FR TestEnrichmentClaimInterruptsARowOfAnEarlierBuild
u35 $F/enrichment.go $FR TestEnrichmentSweepRearmsByCodeIdentity
u36 $F/enrich_failure.go $FR TestEnrichmentSweepRearmsByCodeIdentity
u37 $F/enrich_failure.go $FR TestEnrichmentRulesDigest
u38a $F/enrichment.go $FR TestMarkerRearms|TestEnrichmentMarkerRearms
u38b $F/enrichment.go $FR TestMarkerRearms|TestEnrichmentMarkerRearms
u39 $F/enrichment.go $FR TestEnrichmentMarkerRevisionRearmsOnce
u40a $F/enrichment_marker.go $FR TestEnrichmentMarkerPaces
u40b $F/enrichment_marker.go $FR TestEnrichmentMarkerPaces
u41 $F/enrichment_marker.go $FR TestEnrichmentMarkerDropsOnly|TestResolveMarkerDrops
u42 $F/enrichment_marker.go $FR TestEnrichmentMarkerWriteResetsTheCost
u43 $F/enrichment_migration.go $FR TestMigrateLegacyEnrichmentVerdicts
u44 $F/enrichment_migration.go $FR TestMigrateLegacyEnrichmentVerdicts
c19 $S/fork_enrichment.go $SV TestForkEnrichmentEndsHandlerFailures
u47 $S/fork_enrichment.go $SV TestForkEnrichmentOffForkMode
mk $S/fork_enrichment.go $SV TestForkEnrichmentMarkersOffForkMode
cw cmd/enrichment_verdicts.go ./cmd/ TestEnrichmentVerdictStepsAreWired
f2a $F/enrich_failure.go $FR TestPrepareEnrichTypesModelFailures
f2b $F/enrich_failure.go $FR TestPrepareEnrichTypesModelFailures
f2c $F/enrich_failure.go $FR TestEnrichmentRunnerFailureRearmsUnderTheNextRunner
f3a $F/enrichment_run.go $FR TestEnrichmentRearmIsForItsIdentity
f3b $F/enrichment_run.go $FR TestEnrichmentRearmIsForItsIdentity
f4 $F/enrichment_hold.go $FR TestEnrichmentTrialHeadSkipsAnUnreleasableRow
f5 $F/enrichment_hold.go $FR TestEnrichmentTrialHeadOncePerKeyPerPass
f4s $S/fork_enrichment.go $SV TestForkEnrichmentSweepSkipsAnUnreleasableHead
f3c $F/enrichment.go $FR TestEnrichmentRearmForAGoneBuildIsRedecided
f3d $F/enrichment.go $FR TestEnrichmentRearmForAGoneBuildIsRedecided
f3h $S/fork_enrichment.go $SV TestForkEnrichmentForeignRearmIsNacked
f4p $S/fork_enrichment.go $SV TestForkEnrichmentSweepSkipsAnUnreleasableHead
f5d $F/enrichment.go $FR TestEnrichmentUndecidedHeadDropsThePassCache
f3e $F/enrichment_run.go $FR TestEnrichmentRearmSurvivesAWaitingEnd
f2d $F/enrich_failure.go $FR TestPrepareEnrichTypesModelFailures
f2e $F/chatmodel.go $FR TestImage2TextConfigStoreErrorsAreNotRefusals
EOF
# The embedded-NATS pins (integration tag, no lab service).
while read -r name file run; do
  GOMUT_FLAGS="-tags integration" "$HERE/gomut.sh" "$name" "$file" "$name" "$SV" "$run"
done <<EOF
n47 $S/fork_enrichment.go TestForkEnrichmentShutdownHandsBackOnNATS
n48 $F/enrichment_run.go TestForkEnrichmentFailedFinishReconcilesOnNATS
n49 $F/enrichment_run.go TestForkEnrichmentRedeliveryAgainstAFailingRunOnNATS
EOF
