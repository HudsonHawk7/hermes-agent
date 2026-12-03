"""Parser for ``hermes jump``."""

from __future__ import annotations


def build_jump_parser(subparsers, *, cmd_jump, **_ignored):
    parser = subparsers.add_parser(
        "jump",
        help="Update Hermes without touching the running copy (A/B slots, one-click switch and back)",
        description=(
            "Two checkouts, slots A and B, with hermes-agent a junction to the active one. prepare builds the "
            "inactive slot, switch re-points the junction in a short window, back returns to the slot that last "
            "ran. Every step that changes something only prints its plan unless --apply is given."
        ),
    )
    actions = parser.add_subparsers(dest="jump_command", metavar="{status,prepare,switch,back,adopt}")

    def common(sub, *, by=True):
        group = sub.add_mutually_exclusive_group()
        group.add_argument("--apply", action="store_true", help="Do it (default: print the plan and change nothing)")
        group.add_argument("--dry-run", action="store_true", help="Print the plan (this is the default)")
        if by:
            sub.add_argument("--by", default=None, help="Who started this (recorded in the history)")

    status = actions.add_parser("status", help="Active slot, the other slot's state, the last 5 switches")
    status.add_argument("--json", action="store_true", help="Machine-readable output")
    status.add_argument("--fetch", action="store_true",
                        help="Fetch the tracking remote first (quiet, 60 s limit); without it status never uses the network")

    prepare = actions.add_parser("prepare", help="Build the next version in the inactive slot")
    prepare.add_argument("--to", default=None, help="Commit to build (default: the tracked branch's tip)")
    prepare.add_argument("--skip-desktop", action="store_true", help="Skip the Desktop build and pack")
    prepare.add_argument("--auto", action="store_true",
                         help="For automation: fetch the tracked branch, build its tip in the spare slot at below-normal "
                              "priority, never switch. Takes no other arguments; implies --apply")
    common(prepare, by=False)

    for name, text in (("switch", "Point hermes-agent at the prepared slot"), ("back", "Return to the slot that last ran")):
        sub = actions.add_parser(name, help=text)
        sub.add_argument("--now", action="store_true", help="Switch even while cards are running")
        sub.add_argument("--relaunch-desktop", action="store_true",
                         help="Wait for Desktop to exit, then launch the new slot's Hermes.exe")
        sub.add_argument("--desktop-pid", type=int, default=None,
                         help="Desktop's own process id: after ACCEPTED, wait for exactly that process to exit")
        sub.add_argument("--desktop-wait-timeout", type=float, default=600.0,
                         help="Seconds to wait for --desktop-pid before refusing (default 600)")
        sub.add_argument("--detach", action="store_true", help="Run in the background and return at once")
        common(sub)

    adopt = actions.add_parser("adopt", help="One time: turn today's hermes-agent folder into slot A")
    adopt.add_argument("--wait-seconds", type=float, default=60, help="How long to wait for processes inside it to exit")
    adopt.add_argument("--detach", action="store_true", help="Run in the background and return at once")
    common(adopt)
    layout = actions.add_parser("layout", help="Use a tree of builds: build_slot_a, build_slot_b and a current link")
    layout.add_argument("--tree", required=True, help="The tree folder (for example C:\\HyperDrive_GM)")
    layout.add_argument("--cutover", action="store_true",
                        help="Also point the home's hermes-agent link at the tree's current link (needs everything stopped)")
    common(layout)
    parser.set_defaults(func=cmd_jump)
    return parser
