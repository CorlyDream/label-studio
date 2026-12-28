"""Merge upstream 0039_project_title_max_length with custom 0039_projectmember_unique_and_historical_disable."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('projects', '0039_project_title_max_length'),
        ('projects', '0039_projectmember_unique_and_historical_disable'),
    ]

    operations = []
