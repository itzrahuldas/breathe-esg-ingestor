from django.db import migrations


def remove_unused_global_factors(apps, schema_editor):
    """Most of the old global values did not match the sheet they named. The next upload stores the right ones.

    No row ever pointed to them, because the parsers used their own copies of the values.
    """
    apps.get_model("ingestor", "EmissionFactor").objects.filter(
        client=None, activity_rows=None, source__in=["DEFRA", "CEA"]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [("ingestor", "0005_factor_sources")]

    operations = [migrations.RunPython(remove_unused_global_factors, migrations.RunPython.noop)]
