"""Expose publication, integrity checking, and contextual reading-room actions."""
from . import bulletin, intake, locator, projection, semantics, verify


def configure(db):
    intake.setup(db)
    projection.setup(db)
    verify.setup(db)
    locator.setup(db)
    bulletin.setup(db)


ACTIONS = {
    'stage-catchment-register': intake.stage,
    'publish-catchment-register': projection.project,
    'find-historical-catchment': locator.search,
    'check-catchment-parity-coverage': verify.run,
    'record-school-address-lookup': locator.keep,
    'show-nearby-catchments': semantics.address_neighborhood,
    'show-registered-address-ranges': semantics.boundary_register,
    'source-rejections': intake.rejection_report,
    'read-source-line': intake.line_at,
    'delivery-manifest': intake.manifest,
    'restore-publication': projection.restore,
    'publication-omissions': projection.omissions,
    'source-history': projection.timeline,
    'publication-coverage': projection.coverage_by_edition,
    'browse-source-scope': locator.browse,
    'read-reading-trace': locator.trace_details,
    'replay-reading-trace': locator.replay,
    'review-reading-trace': locator.review,
    'compare-lookup-window': locator.lookup_window,
    'open-reading-traces': locator.open_traces,
    'read-integrity-report': verify.inspect,
    'compare-integrity-reports': verify.compare,
    'list-integrity-reports': verify.listings,
    'open-repair-case': verify.open_case,
    'resolve-repair-case': verify.finish_case,
    'track-recurring-findings': verify.recurring_issues,
    'record-verification-ticket': bulletin.register,
    'read-verification-ticket': bulletin.read_ticket,
    'publish-pending-bulletin': bulletin.publish,
    'supplement-pending-bulletin': bulletin.supplement,
    'read-pending-bulletin': bulletin.read_bulletin,
    'list-verification-tickets': bulletin.tickets,
}

# A ticket is accepted exactly once; retry replays its recorded answer or reason.
REPLAY_ACTIONS = {'record-verification-ticket'}
