from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Service:
    port: int
    skills: tuple[str, ...]
    targets: tuple[str, ...] = ()

    @property
    def url(self):
        return os.getenv(f"CLAIMFORGE_{BY_PORT[self.port].upper()}_URL",
                         f"http://127.0.0.1:{self.port}")


SERVICES = {
    "coverage": Service(9101, ("check_eligibility", "check_authorization",
                               "check_medical_necessity", "retrieve_policy"), ("evidence",)),
    "audit": Service(9102, ("recalculate_reimbursement", "check_duplicates",
                            "check_coding_edits", "reconcile_remittance"), ("evidence",)),
    "evidence": Service(9103, ("gather_evidence", "check_documentation", "request_documentation")),
    "resolution": Service(9104, ("investigate_case", "reinvestigate_case", "propose_resolution",
                                 "draft_appeal", "draft_corrected_claim"),
                          ("coverage", "audit", "evidence")),
    "validator": Service(9105, ("verify_proposal", "verify_concerns", "review_flag")),
    "critic": Service(9106, ("challenge_proposal",), ("validator",)),
    "learning": Service(9107, ("analyze_outcome", "propose_lesson",
                               "propose_instruction_patch", "run_benchmark")),
}
BY_PORT = {service.port: name for name, service in SERVICES.items()}
SKILLS = {skill: name for name, service in SERVICES.items() for skill in service.skills}
MAX_DEPTH = 3
MAX_FANOUT = 3
RECONCILE_SECONDS = 5
LEASE_SECONDS = 12


def fixture_mode():
    return os.getenv("CLAIMFORGE_MODE") == "fixture"


def skill_timeout(skill):
    return float(os.getenv(f"CLAIMFORGE_TIMEOUT_{skill.upper()}", "120"))
