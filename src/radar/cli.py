from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from radar.db.repository import (
    add_career_event,
    audit_data_quality,
    capture_market_snapshot,
    expire_stale_jobs,
    ingest_jobs,
    repair_data_quality,
    save_profile,
    track_application,
)
from radar.importers import load_job_file
from radar.liveness import check_application_status
from radar.pipeline import run_ingestion


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=sys.argv[0].rsplit("/", 1)[-1] or "radar")
    sub = parser.add_subparsers(required=True)
    ingest = sub.add_parser("ingest", help="Busca, clasifica, deduplica y guarda ofertas")
    ingest.add_argument("--source", choices=["computrabajo", "jobspy"], default="computrabajo")
    ingest.add_argument("--query", required=True)
    ingest.add_argument("--location", default="Lima")
    ingest.add_argument("--limit", type=int, default=25)
    ingest.add_argument(
        "--max-age-days",
        type=int,
        default=14,
        help="Solo guarda ofertas fechadas dentro de este rango (por defecto: 14)",
    )
    ingest.set_defaults(run=lambda a: run_ingestion(a.source, a.query, a.location, a.limit, a.max_age_days))
    profile = sub.add_parser("profile", help="Guarda el perfil explícitamente y recalcula scores")
    profile.set_defaults(run=lambda a: _save_profile(parser, a))
    profile.add_argument("--name", required=True)
    profile.add_argument("--education", default=None)
    profile.add_argument("--area", action="append", default=[])
    profile.add_argument("--location", action="append", default=[])
    profile.add_argument(
        "--work-mode", action="append", choices=["onsite", "hybrid", "remote"], default=[]
    )
    profile.add_argument("--skill", action="append", default=[], help="Skill=nivel; niveles: none,basic,intermediate,advanced")
    event = sub.add_parser("career-event", help="Registra un hecho de evolución profesional")
    event.add_argument("--type", required=True, choices=["employment", "education", "course", "certification", "project", "interview", "achievement", "skill_update", "goal_update", "note"])
    event.add_argument("--title", required=True)
    event.add_argument("--description", default=None)
    event.add_argument("--started-on", default=None)
    event.add_argument("--ended-on", default=None)
    event.set_defaults(run=lambda a: {"event_id": add_career_event(None, a.type, a.title, a.description, a.started_on, a.ended_on)})
    snapshot = sub.add_parser("market-snapshot", help="Guarda una fotografía del mercado")
    snapshot.add_argument("--date", default=None, dest="snapshot_date")
    snapshot.set_defaults(run=lambda a: {"metrics_saved": capture_market_snapshot(a.snapshot_date)})
    application = sub.add_parser("application", help="Registra el estado de una postulación")
    application.add_argument("--job-id", required=True)
    application.add_argument("--status", default="saved", choices=["new", "reviewed", "saved", "ignored", "applied", "responded", "interview", "offer", "rejected", "expired"])
    application.add_argument("--notes", default=None)
    application.set_defaults(run=lambda a: {"application_id": track_application(a.job_id, a.status, a.notes)})
    importer = sub.add_parser("import-jobs", help="Importa ofertas desde CSV/JSON de un portal")
    importer.add_argument("--file", required=True)
    importer.add_argument("--source", required=True, help="linkedin, bumeran, laborum, empleos-peru o ATS")
    importer.set_defaults(run=lambda a: ingest_jobs(load_job_file(a.file, a.source)))
    skill = sub.add_parser("skill", help="Genera la skill de agente (SKILL.md) para clientes MCP")
    skill.set_defaults(run=_export_skill)
    skill.add_argument("action", choices=["export"])
    skill.add_argument("--out", default="skills", help="Directorio de salida (por defecto: ./skills)")
    refresh = sub.add_parser("refresh", help="Captura programada del mercado con las búsquedas de la carrera activa")
    refresh.set_defaults(run=lambda a: _refresh(parser, a))
    refresh.add_argument("--cities", default=None, help="Ciudades extra separadas por comas (por defecto RADAR_CITIES)")
    refresh.add_argument("--max-age-days", type=int, default=None, help="Ventana de frescura (por defecto RADAR_MAX_AGE_DAYS o 10)")
    refresh.add_argument("--scheduled", action="store_true", help="Ejecuta solo si venció el intervalo guardado")
    refresh.add_argument('--mode', choices=['regular', 'incremental', 'districts', 'regions', 'global', 'deep'], default='regular',
                         help='Captura normal, novedades, barrido de distritos o captura profunda')
    refresh.add_argument("--no-computrabajo", action="store_true", help="Omite Computrabajo en esta corrida")
    career = sub.add_parser("career", help="Herramientas para paquetes de carrera")
    career.set_defaults(run=lambda a: _career(parser, a))
    career.add_argument("action", choices=["validate", "list"])
    career.add_argument("target", nargs="?", help="Ruta del JSON o id del paquete (validate)")
    mcp = sub.add_parser("mcp", help="Conecta un cliente de IA al servidor MCP de Radar")
    mcp.set_defaults(run=lambda a: _mcp(parser, a))
    mcp.add_argument("action", choices=["config", "install"])
    mcp.add_argument("client", nargs="?", choices=["claude_desktop", "cursor", "gemini_cli"], help="Cliente (install)")
    backup = sub.add_parser("backup", help="Copia consistente de la base en backups/ (conserva las últimas)")
    backup.set_defaults(run=_backup)
    repair = sub.add_parser("repair-data", help="Repara modalidad, sector, salario y horario incompletos")
    repair.set_defaults(run=lambda _: repair_data_quality())
    audit = sub.add_parser("audit-data", help="Audita duplicados, clasificación comercial y consistencia SQL")
    audit.set_defaults(run=lambda _: audit_data_quality())
    expire = sub.add_parser("expire-stale", help="Desactiva ofertas que ninguna fuente volvió a ver")
    expire.add_argument("--days", type=int, default=45, help="Días sin ser vista antes de desactivar (default: 45)")
    expire.set_defaults(run=lambda a: {"deactivated": expire_stale_jobs(a.days)})
    check = sub.add_parser("check-applications", help="Visita URLs activas y detecta ofertas cerradas")
    check.add_argument("--limit", type=int, default=50, help="Máximo de ofertas a revisar en esta corrida")
    check.add_argument("--recheck-after-days", type=int, default=3, help="Días antes de volver a revisar una oferta ya chequeada")
    check.set_defaults(run=lambda a: check_application_status(a.limit, a.recheck_after_days))
    return parser


def main() -> None:
    from multiprocessing import freeze_support

    freeze_support()
    from radar.security import restrict_umask

    restrict_umask()
    load_dotenv()
    args = _parser().parse_args()
    print(args.run(args))


def _save_profile(parser, args):
    if any("=" not in item for item in args.skill):
        parser.error("usa --skill nombre=nivel")
    skills = dict(item.split("=", 1) for item in args.skill)
    invalid = set(skills.values()) - {"none", "basic", "intermediate", "advanced"}
    if invalid:
        parser.error(f"niveles inválidos: {sorted(invalid)}")
    return {"profile_id": save_profile(args.name, args.education, args.area, args.location, args.work_mode, skills)}


def _export_skill(args):
    from radar.skill_export import export

    return {"skill": str(export(Path(args.out)))}


def _mcp(parser, args):
    from radar import mcp_config

    if args.action == "install" and not args.client:
        parser.error("install necesita el cliente: claude_desktop, cursor o gemini_cli")
    result = mcp_config.describe() if args.action == "config" else mcp_config.install(args.client)
    return json.dumps(result, indent=2, ensure_ascii=False)


def _career(parser, args):
    from radar.careers import PACKS_DIR, list_packs, user_packs_dir, validate_pack_file

    if args.action == "list":
        for pack in list_packs():
            print(f"{pack.id}\t{pack.name}\t{len(pack.all_areas)} áreas\t{len(pack.skills)} skills")
        raise SystemExit(0)
    if not args.target:
        parser.error("validate necesita la ruta del JSON o el id del paquete")
    candidates = [Path(args.target), PACKS_DIR / f"{args.target}.json", user_packs_dir() / f"{args.target}.json"]
    path = next((c for c in candidates if c.is_file()), None)
    if path is None:
        parser.error(f"No existe el paquete: {args.target}")
    report = validate_pack_file(path)
    print(report)
    raise SystemExit(1 if report["errors"] else 0)


def _refresh(parser, args):
    from radar.capture import run_capture
    from radar.scheduled_capture import capture_lock, run_scheduled

    capture_args = (args.cities, args.max_age_days, False if args.no_computrabajo else None)
    if args.scheduled:
        if args.mode != 'regular':
            parser.error('--scheduled usa el plan normal; usa --mode sin --scheduled para una captura puntual')
        summary = run_scheduled(*capture_args)
    else:
        with capture_lock() as acquired:
            if not acquired:
                raise SystemExit("Ya hay una captura en curso.")
            try:
                summary = run_capture(*capture_args, mode=args.mode)
            except ValueError as exc:
                parser.error(str(exc))
    raise SystemExit({"partial": 2, "failed": 1}.get(summary["status"], 0))


def _backup(_):
    from radar.system import backup_database

    return backup_database()


def ingest_main() -> None:
    """`ingest-radar` entry point: same as `radar ingest ...` without the subcommand."""
    if len(sys.argv) < 2 or sys.argv[1] != "ingest":
        sys.argv[1:1] = ["ingest"]
    main()


if __name__ == "__main__":
    main()
