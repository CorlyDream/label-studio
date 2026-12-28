"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

import io
import os
from unittest.mock import patch

from data_export.models import ConvertedFormat, Export
from django.conf import settings
from django.core.files.base import ContentFile
from django.test import override_settings
from django.urls import reverse
from projects.models import ProjectMember
from projects.tests.access_setup import make_access_world
from ranged_fileresponse import RangedFileResponse
from rest_framework.test import APITestCase


def _export_list_url(project):
    return reverse('data_export:api-projects:project-exports-list', kwargs={'pk': project.id})


def _export_download_url(project, export):
    return reverse(
        'data_export:api-projects:project-exports-download',
        kwargs={'pk': project.id, 'export_pk': export.id},
    )


def _auth_export(client, project):
    return client.get(
        reverse('data_export:project-export-files-auth-check'),
        HTTP_X_ORIGINAL_URI=f'/export/{project.id}-snapshot.json',
    )


def _complete_export(export):
    export.status = Export.Status.COMPLETED
    export.file.save('snapshot.json', ContentFile(b'[]'), save=False)
    export.save(update_fields=['status', 'file'])


@override_settings(USE_NGINX_FOR_EXPORT_DOWNLOADS=False)
class ExportAccessTests(APITestCase):
    def test_member_can_export_own_project_and_cannot_access_hidden_project_exports(self):
        world = make_access_world()
        existing = Export.objects.create(project=world.project_1, created_by=world.creator)
        _complete_export(existing)
        hidden = Export.objects.create(project=world.project_2, created_by=world.owner)
        _complete_export(hidden)
        self.client.force_authenticate(world.member_a)

        opened = []

        def track_open(*args, **kwargs):
            opened.append(args)
            return RangedFileResponse(*args, **kwargs)

        with (
            patch('data_export.models.Export.run_file_exporting') as export_job,
            patch('data_export.api.RangedFileResponse', side_effect=track_open),
        ):
            created = self.client.post(_export_list_url(world.project_1), {}, format='json')
            downloaded = self.client.get(_export_download_url(world.project_1, existing))
            authorized = _auth_export(self.client, world.project_1)

            hidden_exports_before = Export.objects.filter(project=world.project_2).count()
            opened.clear()
            export_job.reset_mock()

            hidden_create = self.client.post(_export_list_url(world.project_2), {}, format='json')
            hidden_download = self.client.get(_export_download_url(world.project_2, hidden))
            hidden_auth = _auth_export(self.client, world.project_2)

        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(downloaded.status_code, 200)
        self.assertEqual(authorized.status_code, 200, authorized.content)
        self.assertIn(hidden_create.status_code, (403, 404), hidden_create.content)
        self.assertIn(hidden_download.status_code, (403, 404), hidden_download.content)
        self.assertIn(hidden_auth.status_code, (403, 404), hidden_auth.content)
        self.assertEqual(Export.objects.filter(project=world.project_2).count(), hidden_exports_before)
        export_job.assert_not_called()
        self.assertEqual(opened, [])

    def test_creator_can_create_export(self):
        world = make_access_world()
        self.client.force_authenticate(world.creator)
        with patch('data_export.models.Export.run_file_exporting'):
            created = self.client.post(_export_list_url(world.project_1), {}, format='json')
        self.assertEqual(created.status_code, 201, created.content)
        self.assertTrue(Export.objects.filter(project=world.project_1, created_by=world.creator).exists())
        authorized = _auth_export(self.client, world.project_1)
        self.assertEqual(authorized.status_code, 200, authorized.content)

    def test_revoked_member_cannot_open_an_export_created_earlier(self):
        world = make_access_world()
        self.client.force_authenticate(world.member_a)

        with patch('data_export.models.Export.run_file_exporting'):
            created = self.client.post(_export_list_url(world.project_1), {}, format='json')
        self.assertEqual(created.status_code, 201, created.content)
        export = Export.objects.get(project=world.project_1, created_by=world.member_a)
        _complete_export(export)

        ProjectMember.objects.filter(project=world.project_1, user=world.member_a).update(enabled=False)

        opened = []

        def track_open(*args, **kwargs):
            opened.append(args)
            return RangedFileResponse(*args, **kwargs)

        with patch('data_export.api.RangedFileResponse', side_effect=track_open):
            downloaded = self.client.get(_export_download_url(world.project_1, export))

        self.assertIn(downloaded.status_code, (403, 404))
        self.assertEqual(opened, [])
        self.assertTrue(Export.objects.filter(id=export.id).exists())

    def test_hidden_project_list_delete_and_convert_exports_are_denied(self):
        world = make_access_world()
        existing = Export.objects.create(project=world.project_1, created_by=world.creator)
        hidden = Export.objects.create(project=world.project_2, created_by=world.owner)
        conversions_before = ConvertedFormat.objects.count()
        self.client.force_authenticate(world.member_a)
        own_detail = reverse(
            'data_export:api-projects:project-exports-detail',
            kwargs={'pk': world.project_1.id, 'export_pk': existing.id},
        )
        hidden_detail = reverse(
            'data_export:api-projects:project-exports-detail',
            kwargs={'pk': world.project_2.id, 'export_pk': hidden.id},
        )
        hidden_convert = reverse(
            'data_export:api-projects:project-exports-convert',
            kwargs={'pk': world.project_2.id, 'export_pk': hidden.id},
        )

        self.assertEqual(self.client.get(_export_list_url(world.project_1)).status_code, 200)
        self.assertEqual(self.client.get(own_detail).status_code, 200)

        with patch('data_export.api.start_job_async_or_sync') as enqueue:
            hidden_list = self.client.get(_export_list_url(world.project_2))
            hidden_detail_response = self.client.get(hidden_detail)
            hidden_delete = self.client.delete(hidden_detail)
            hidden_converted = self.client.post(hidden_convert, {'export_type': 'CSV'}, format='json')

        self.assertIn(hidden_list.status_code, (403, 404), hidden_list.content)
        self.assertIn(hidden_detail_response.status_code, (403, 404), hidden_detail_response.content)
        self.assertIn(hidden_delete.status_code, (403, 404), getattr(hidden_delete, 'content', b''))
        self.assertIn(hidden_converted.status_code, (403, 404), hidden_converted.content)
        self.assertTrue(Export.objects.filter(id=hidden.id).exists())
        self.assertEqual(ConvertedFormat.objects.count(), conversions_before)
        enqueue.assert_not_called()

    def test_hidden_project_sync_export_and_export_files_are_denied(self):
        world = make_access_world()
        self.client.force_authenticate(world.member_a)
        generated = []
        listed_dirs = []
        real_listdir = os.listdir

        def fake_generate(*args, **kwargs):
            generated.append(args)
            return io.BytesIO(b'[]'), 'application/json', 'export.json'

        def track_listdir(path):
            if os.path.abspath(path) == os.path.abspath(settings.EXPORT_DIR):
                listed_dirs.append(path)
                return []
            return real_listdir(path)

        with (
            patch('data_export.api.DataExport.generate_export_file', side_effect=fake_generate),
            patch('data_export.api.os.listdir', side_effect=track_listdir),
        ):
            hidden_sync = self.client.get(
                reverse('data_export:api-projects:project-export', kwargs={'pk': world.project_2.id})
            )
            hidden_files = self.client.get(
                reverse('data_export:api-projects:project-export-files', kwargs={'pk': world.project_2.id})
            )

        self.assertIn(hidden_sync.status_code, (403, 404))
        self.assertIn(hidden_files.status_code, (403, 404), getattr(hidden_files, 'content', b''))
        self.assertEqual(generated, [])
        self.assertEqual(listed_dirs, [])
