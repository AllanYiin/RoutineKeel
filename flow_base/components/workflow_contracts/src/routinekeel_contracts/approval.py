"""Shared recognition of a user's explicit workflow-finalization reply."""

FINALIZATION_APPROVALS = frozenset({
    "是",
    "yes",
    "送交工作流定稿",
    "是，送交工作流定稿",
    "確認送交工作流定稿",
    "同意送交工作流定稿",
    "請送交工作流定稿",
    "submit for finalization",
})


def is_finalization_approval(user_text):
    return (isinstance(user_text, str)
            and user_text.strip().rstrip("。！.!").strip().casefold() in FINALIZATION_APPROVALS)
