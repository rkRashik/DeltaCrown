from django.db import migrations


def add_role(apps, schema_editor):
    StaffRole = apps.get_model("tournaments", "StaffRole")
    if not StaffRole.objects.filter(code="media_editor").exists() and not StaffRole.objects.filter(name="Media editor").exists():
        StaffRole.objects.create(
            name="Media editor", code="media_editor",
            description="Reviews player videos, links them to matches and publishes them on the match page.",
            capabilities={"manage_media": True, "view_all": True},
        )


def remove_role(apps, schema_editor):
    apps.get_model("tournaments", "StaffRole").objects.filter(code="media_editor").delete()


class Migration(migrations.Migration):
    dependencies = [("tournaments", "0075_clip_trim_window")]
    operations = [migrations.RunPython(add_role, remove_role)]
