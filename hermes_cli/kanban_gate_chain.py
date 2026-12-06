"""File a UI gate chain that can finish in order.

Probe posts force/ui-proof. Critiquo posts force/ui-verified and cannot start
until the proof is done. The merge card is last, and it is the only card that
waits on every repository-required check plus the merge.
A card never parents the cards that produce the statuses it waits on.

The JocastaNu review card is filed only when the review gate is on
(``FORCE_JOCASTANU_GATE=1``); the merge card then waits on the review. With the
gate off nothing posts force/code-review, so filing a review card would leave
the chain stuck on a status no card produces.

The merge card owns the merge, so the caller names who merges: Dark Eye on
Force 2.1, the owning agent elsewhere.
"""

from __future__ import annotations

from hermes_cli.kanban_db import create_task

PROOF = "force/ui-proof"
VERIFIED = "force/ui-verified"
REVIEW = "force/code-review"


def file_ui_gate_chain(
    conn,
    *,
    pr_url: str,
    title: str,
    merge_assignee: str,
    required_checks: bool = True,
    review: bool = False,
) -> dict[str, str]:
    """Create probe → critiquo → (review) → merge. Returns the card ids by name.

    ``required_checks`` mirrors the base branch: True (the default) files a
    merge card that owns ``#all,merged`` because the branch enforces the gate
    contexts. A branch with no required checks passes False, and the merge card
    names the two contexts it knows about plus the merge instead — ``#all`` on
    such a branch would have nothing to check and would never close.
    """
    url = pr_url.split("#", 1)[0]
    probe = create_task(
        conn,
        title=f"UI proof: {title}",
        assignee="probe",
        body=f"Post {PROOF} on {url}. This card owns that check only.",
        completion_contract=f"{url}#{PROOF}",
    )
    crit = create_task(
        conn,
        title=f"UI verify: {title}",
        assignee="critiquo",
        parents=[probe],
        body=f"Post {VERIFIED} on {url} after the proof card is done.",
        completion_contract=f"{url}#{VERIFIED}",
    )
    ids = {"probe": probe, "critiquo": crit}
    last = crit
    if review:
        last = create_task(
            conn,
            title=f"Code review: {title}",
            assignee="jocastanu",
            parents=[crit],
            body=f"Post {REVIEW} on {url}. This card owns that check only.",
            completion_contract=f"{url}#{REVIEW}",
        )
        ids["jocastanu"] = last
    owned = "all" if required_checks else f"{PROOF},{VERIFIED}"
    ids["merge"] = create_task(
        conn,
        title=f"Merge: {title}",
        assignee=merge_assignee,
        parents=[last],
        body=(
            f"Merge {url} once its checks are green. This card owns every "
            "repository-required check plus the merge."
        ),
        completion_contract=f"{url}#{owned},merged",
    )
    return ids
