"""Public artifact ownership boundaries, independent of installed extensions."""

EXTENSION_ARTIFACT_ROOTS = ("guidance", "guidance_reviews")


def is_extension_artifact_path(relative: str) -> bool:
    parts = str(relative).split("/")
    return len(parts) > 1 and parts[0].casefold() in EXTENSION_ARTIFACT_ROOTS
