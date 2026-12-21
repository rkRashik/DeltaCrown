"""Create WebP derivatives for existing allowlisted public artwork, in explicit bounded batches.

Never run by deploys, migrations or startup. Default is a read-only dry run (counts only). `--apply` needs one
`--model` and writes only new derivative files next to the originals (same storage); originals and database
rows are never touched. Output is counts and a resume cursor only: no names, ids, URLs or image content. Safe
to repeat: finished records report `exists` without reading the original.

Bounded, resumable:  generate_image_derivatives --apply --model games.game --limit 20 --max-seconds 120
then repeat with --after-pk <printed cursor> until it prints `complete`; then the next model.

Hard limits (storage may be degraded or metered, so every one stops the run *before* the next record, leaves the
cursor on the last finished record, and never skips a record silently):
  --max-source-mb   no record is started if reading all of its originals would pass the budget
  --max-errors      consecutive failing records (provider error/throttle/outage) before the run aborts
  --sleep           pause between records
Failed or deferred records are listed (`retry: --pk ...`) so they can be re-run explicitly with --pk.
"""
import math
import time
from collections import Counter

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError

from apps.common.media import derivatives
from apps.common.media.fields import enabled

MODELS = sorted({label for label, _ in derivatives.ALLOWED})
MAX_SLEEP = 60


class Command(BaseCommand):
    help = "Generate resized WebP derivatives for allowlisted public artwork (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Write derivatives (default: dry run).")
        parser.add_argument("--model", choices=MODELS, help="Required with --apply.")
        parser.add_argument("--limit", type=int, default=20, help="Max records per run (default 20).")
        parser.add_argument("--after-pk", type=int, default=0, help="Resume after this primary key.")
        parser.add_argument("--pk", help="Comma-separated primary keys to (re)process instead of a cursor run, e.g. the printed retry list.")
        parser.add_argument("--max-seconds", type=int, default=120, help="Stop starting new records after this long.")
        parser.add_argument("--max-source-mb", type=float, default=0,
                            help="Hard cap on MB of originals read per run (0 = no cap); checked before each record.")
        parser.add_argument("--sleep", type=float, default=0, help=f"Pause this many seconds between records (0-{MAX_SLEEP}).")
        parser.add_argument("--max-errors", type=int, default=3, help="Abort after this many consecutive failing records.")

    def handle(self, *args, **options):
        if not enabled():
            raise CommandError("Governed media is not enabled (OWNLOBBY_MEDIA_MODE legacy): nothing to do.")
        if options["limit"] < 1 or options["max_seconds"] < 1 or options["after_pk"] < 0 or options["max_errors"] < 1:
            raise CommandError("--limit, --max-seconds and --max-errors must be positive and --after-pk non-negative.")
        mb, sleep = options["max_source_mb"], options["sleep"]
        if not math.isfinite(mb) or mb < 0:
            raise CommandError("--max-source-mb must be a finite number, 0 or more.")
        if not math.isfinite(sleep) or not 0 <= sleep <= MAX_SLEEP:
            raise CommandError(f"--sleep must be between 0 and {MAX_SLEEP} seconds.")
        try:
            options["pks"] = sorted({int(x) for x in (options["pk"] or "").split(",") if x.strip()})
        except ValueError:
            raise CommandError("--pk must be a comma-separated list of integers.") from None
        if options["apply"] and not options["model"]:
            raise CommandError("--apply requires --model (one model per run keeps the cursor unambiguous).")
        if (options["after_pk"] or options["pks"]) and not options["model"]:
            raise CommandError("--after-pk and --pk require --model.")
        if options["pks"] and options["after_pk"]:
            raise CommandError("Use either --pk or --after-pk, not both.")
        for label in [options["model"]] if options["model"] else MODELS:
            self._run(apps.get_model(label), options)

    def _run(self, model, options):
        label = model._meta.label_lower
        names = sorted(name for lab, name in derivatives.ALLOWED
                       if lab == label and derivatives.allowed(model._meta.get_field(name)))
        if not names:
            self.stdout.write(f"{model._meta.label}: not supported in the current media mode (published on the CDN)")
            return
        deadline = time.monotonic() + options["max_seconds"]
        rows = model._base_manager.order_by("pk")
        rows = rows.filter(pk__in=options["pks"]) if options["pks"] else rows.filter(pk__gt=options["after_pk"])
        if not options["apply"]:
            self.stdout.write(f"{model._meta.label}: {rows.count()} record(s) after cursor, fields: {', '.join(names)} "
                              "(dry run: nothing was written; use --apply --model)")
            return
        budget = int(options["max_source_mb"] * 1024 * 1024)
        counts, done, cursor, stop = Counter(), 0, options["after_pk"], ""
        read, streak, retry, blocked = 0, 0, [], False
        for obj in rows.iterator(chunk_size=50):
            if done >= options["limit"]:
                stop = "limit"
            elif time.monotonic() > deadline:
                stop = "time"
            if stop:
                break
            blobs = [b for b in (getattr(obj, n) for n in names) if b]
            if budget:  # every field of the record is counted before any of it is read
                try:
                    need = sum(b.size for b in blobs)
                except Exception:
                    counts["error"] += 1
                    streak += 1
                    blocked = True
                    retry.append(obj.pk)
                    if streak >= options["max_errors"]:
                        stop = "errors"
                        break
                    continue
                if read + need > budget:
                    if done == 0 and not options["pks"]:
                        raise CommandError(f"Record {obj.pk} alone needs {need / 1048576:.1f} MB, above --max-source-mb; "
                                           "raise the budget or process it explicitly with --pk after approval.")
                    stop = "budget"
                    break
                read += need
            statuses = [derivatives.generate(b) for b in blobs]
            counts.update(statuses)
            done += 1
            if "error" in statuses:
                streak += 1
                blocked = True  # the cursor stays before the first failed record so a resume retries it
                retry.append(obj.pk)
                if streak >= options["max_errors"]:
                    stop = "errors"
                    break
            else:
                streak = 0
                if {"too_large", "unsupported", "missing"} & set(statuses):
                    retry.append(obj.pk)  # deferred or needs a decision; listed, never silently dropped
                if not blocked:
                    cursor = obj.pk
            if options["sleep"]:
                time.sleep(options["sleep"])
        for status, n in sorted(counts.items()):
            self.stdout.write(f"{model._meta.label} {status}: {n}")
        if budget:
            self.stdout.write(f"{model._meta.label}: read budget used {read / 1048576:.1f} of {budget / 1048576:.1f} MB")
        if retry:
            self.stdout.write(f"{model._meta.label}: retry: --model {model._meta.label} --pk {','.join(map(str, sorted(set(retry))))}")
        if options["pks"]:
            self.stdout.write(f"{model._meta.label}: processed {done} listed record(s)")
        else:
            self.stdout.write(f"{model._meta.label}: processed {done} record(s); " + (
                f"more remain (stopped on {stop}); resume with --model {model._meta.label} --after-pk {cursor}" if stop else "complete"))
        if stop == "errors" or (counts["error"] and not options["pks"]):
            raise CommandError(f"{counts['error']} image(s) failed"
                               + ("; run aborted after repeated failures (storage outage or throttling?)" if stop == "errors" else "")
                               + "; originals are untouched")
