"""
Mazdor skills — progressive disclosure system (Lesson 4).
Tier 1: catalog (one-line descriptions, always in prompt).
Tier 2: full SKILL.md body (loaded on invoke).
Tier 3: bundled files (agent reads on demand).
"""

from pathlib import Path
from config import SKILLS_DIR


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Parse YAML-like frontmatter from a SKILL.md file.
    Returns (metadata_dict, body_text).
    """
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta = {}
    for line in parts[1].strip().splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            meta[key.strip()] = val.strip()
    return meta, parts[2].strip()


def load_skills_catalog(cwd: Path) -> dict[str, dict]:
    """Scan .mazdor/skills/ and return {name: {description, path, meta, body}}."""
    skills_dir = cwd / SKILLS_DIR
    if not skills_dir.exists():
        return {}
    catalog = {}
    for skill_folder in sorted(skills_dir.iterdir()):
        skill_md = skill_folder / "SKILL.md"
        if not skill_md.exists():
            continue
        try:
            text = skill_md.read_text(encoding="utf-8")
            meta, body = parse_frontmatter(text)
            name = meta.get("name", skill_folder.name)
            desc = meta.get("description", "No description.")
            catalog[name] = {
                "name": name,
                "description": desc,
                "path": str(skill_md),
                "meta": meta,
                "body": body,
                "resource_dir": str(skill_folder),
            }
        except Exception:
            continue
    return catalog


def format_skill_payload(skill: dict, cwd: Path) -> str:
    """Format a skill for tier-2 loading: body + manifest of bundled files."""
    payload = skill["body"]
    resource_dir = Path(skill["resource_dir"])
    files = [f.name for f in resource_dir.iterdir()
             if f.is_file() and f.name != "SKILL.md"]
    if files:
        rel_dir = resource_dir.relative_to(cwd)
        listing = "\n".join(f"- {rel_dir}/{name}" for name in files)
        payload += (
            f"\n\nBundled files for this skill (use these EXACT paths):\n"
            f"{listing}\n"
            "Read them with the `read` tool; run scripts with `bash`."
        )
    return payload