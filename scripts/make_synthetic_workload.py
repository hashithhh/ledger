"""Generate workloads/synthetic-helpdesk.json: a SYNTHETIC scripted workload (vault 1.9).

Fictional company, fictional documents, fictional facts. No real data, no personal data. The file is
generated, not hand-edited: tests/test_workload.py checks the committed file equals this output.

    python scripts/make_synthetic_workload.py
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "workloads" / "synthetic-helpdesk.json"

# (doc_id, title, [(fact_id, subject phrase, answer sentence), ...]) -- all invented.
DOCS = [
    (
        "returns",
        "Returns policy (Fictional Parcel Co.)",
        [
            (
                "return-window",
                "the return window for unopened items",
                "Unopened items can be returned within 45 days.",
            ),
            (
                "return-damaged",
                "the return window for damaged items",
                "Damaged items can be returned within 90 days.",
            ),
            (
                "return-label",
                "who pays for the return label",
                "Fictional Parcel Co. pays for every return label.",
            ),
        ],
    ),
    (
        "refunds",
        "Refunds",
        [
            ("refund-speed", "how long a card refund takes", "Card refunds settle within 6 business days."),
            (
                "refund-limit",
                "the refund limit an agent can approve alone",
                "Alone, an agent can approve refunds up to a limit of 250 credits.",
            ),
            (
                "refund-escalate",
                "who approves refunds above the agent limit",
                "A team lead must approve refunds above the agent limit of 250 credits.",
            ),
        ],
    ),
    (
        "shipping",
        "Shipping zones",
        [
            ("zone-a", "the delivery time for zone A", "Zone A deliveries arrive in 2 days."),
            ("zone-b", "the delivery time for zone B", "Zone B deliveries arrive in 4 days."),
            ("zone-c", "the delivery time for zone C", "Zone C deliveries arrive in 9 days."),
            ("express-fee", "the express shipping fee", "Express shipping costs 12 credits."),
        ],
    ),
    (
        "oncall",
        "On-call runbook",
        [
            (
                "rollback-budget",
                "the rollback budget for a bad deploy",
                "A bad deploy must be rolled back within 8 minutes.",
            ),
            ("page-ack", "the time to acknowledge a page", "Pages must be acknowledged within 5 minutes."),
            (
                "sev1-bridge",
                "when a SEV1 bridge is opened",
                "A SEV1 bridge opens as soon as two services are down.",
            ),
        ],
    ),
    (
        "accounts",
        "Account security",
        [
            ("pw-length", "the minimum password length", "Passwords need at least 14 characters."),
            ("mfa", "which accounts need MFA", "Every staff account needs MFA."),
            (
                "lockout",
                "how many failed logins lock an account",
                "Seven failed logins lock an account for 30 minutes.",
            ),
        ],
    ),
    (
        "warranty",
        "Warranty",
        [
            ("warranty-length", "the standard warranty length", "The standard warranty lasts 18 months."),
            (
                "warranty-extended",
                "the price of the extended warranty",
                "The extended warranty costs 40 credits.",
            ),
            (
                "warranty-claim",
                "how to file a warranty claim",
                "Warranty claims are filed through the claims form, form W-7.",
            ),
        ],
    ),
    (
        "support-hours",
        "Support hours",
        [
            ("hours-weekday", "the weekday support hours", "Weekday support runs 07:00 to 21:00."),
            ("hours-weekend", "the weekend support hours", "Weekend support runs 09:00 to 17:00."),
            (
                "holiday",
                "support on public holidays",
                "There is no phone support on public holidays; chat stays open.",
            ),
        ],
    ),
    (
        "loyalty",
        "Loyalty programme",
        [
            ("points-rate", "how many points a purchase earns", "Each credit spent earns 3 loyalty points."),
            ("points-expiry", "when loyalty points expire", "Loyalty points expire after 24 months."),
            (
                "tier-gold",
                "the spend needed for gold tier",
                "Gold tier needs 2000 credits of spend in a year.",
            ),
            ("tier-perk", "the gold tier perk", "The gold tier perk is free express shipping."),
        ],
    ),
]

TEMPLATES = [
    "What is {s}?",
    "Remind me, what is {s}?",
    "Quick question: what is {s}?",
    "Can you tell me {s}?",
    "A customer is asking about {s}. What should I tell them?",
    "According to the handbook, what is {s}?",
    "What does the policy say about {s}?",
    "I need {s} for a ticket.",
]


def build() -> dict:
    documents, questions = [], []
    for doc_id, title, facts in DOCS:
        documents.append({"id": doc_id, "title": title, "text": " ".join(answer for _, _, answer in facts)})
        for fact_id, subject, answer in facts:
            for n, template in enumerate(TEMPLATES):
                questions.append({
                    "id": f"{fact_id}-{n}",
                    "question": template.format(s=subject),
                    "doc_ids": [doc_id],
                    "fact_id": fact_id,
                    "expected": answer,
                })  # fmt: skip
    return {
        "name": "synthetic-helpdesk",
        "dataset": "synthetic",
        "description": "SYNTHETIC scripted workload: fictional company, invented documents and facts.",
        "documents": documents,
        "questions": questions,
    }


def render() -> str:
    return json.dumps(build(), indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.write_bytes(render().encode("utf-8"))
    print(f"wrote {OUT} ({len(build()['questions'])} questions)")
