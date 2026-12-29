"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

from io import BytesIO
from unittest.mock import patch

from data_import.models import FileUpload
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image
from projects.models import ProjectImport, ProjectReimport
from projects.tests.access_setup import make_access_world
from ranged_fileresponse import RangedFileResponse
from rest_framework.test import APITestCase
from tasks.models import Prediction, Task
from tasks.tests.factories import TaskFactory


def _save_upload(project, user, name='tasks.json'):
    upload = FileUpload(user=user, project=project)
    upload.file.save(name, ContentFile(b'[{"data": {"text": "one"}}]'), save=True)
    return upload


def _uploaded_file_url(upload):
    prefix = settings.UPLOAD_DIR.rstrip('/') + '/'
    filename = upload.file.name
    if filename.startswith(prefix):
        filename = filename[len(prefix) :]
    return reverse('data_import:data-upload', kwargs={'filename': filename})


class ImportAccessTests(APITestCase):
    def test_image_upload_creates_one_task_each_time_for_members_and_managers(self):
        world = make_access_world()
        url = reverse('data_import:api-projects:project-upload-image', kwargs={'pk': world.project_1.id})
        data = BytesIO()
        Image.new('RGB', (1, 1)).save(data, format='PNG')
        task_ids = []
        for user in (world.member_a, world.member_a, world.creator):
            self.client.force_authenticate(user)
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(url, {'image': SimpleUploadedFile('one.png', data.getvalue())})
            self.assertEqual(response.status_code, 201, response.content)
            task = Task.objects.get(pk=response.data['task_id'], project=world.project_1)
            self.assertEqual(task.file_upload.user_id, user.id)
            self.assertEqual(task.data['file_name'], 'one.png')
            self.assertNotIn('upload_batch', task.data)
            task_ids.append(task.pk)
        self.assertEqual(len(set(task_ids)), 3)

    def test_image_upload_stores_batch_and_original_filename_in_task_data(self):
        world = make_access_world()
        world.project_1.label_config = '<View><Image name="image" value="$image"/></View>'
        world.project_1.save()
        url = reverse('data_import:api-projects:project-upload-image', kwargs={'pk': world.project_1.id})
        data = BytesIO()
        Image.new('RGB', (1, 1)).save(data, format='PNG')
        self.client.force_authenticate(world.member_a)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                url,
                {
                    'image': SimpleUploadedFile(r'C:\local\photos\defect_01.png', data.getvalue()),
                    'upload_batch': '20261227-1635-a3f8',
                },
            )
        self.assertEqual(response.status_code, 201, response.content)
        task = Task.objects.get(pk=response.data['task_id'], project=world.project_1)
        self.assertIn('image', task.data)
        self.assertEqual(task.data['file_name'], 'defect_01.png')
        self.assertEqual(task.data['upload_batch'], '20261227-1635-a3f8')
        world.project_1.summary.refresh_from_db()
        self.assertIn('file_name', world.project_1.summary.all_data_columns)
        self.assertIn('upload_batch', world.project_1.summary.all_data_columns)

    def test_image_upload_rejects_other_payloads_and_hidden_projects(self):
        world = make_access_world()
        self.client.force_authenticate(world.member_a)
        url = reverse('data_import:api-projects:project-upload-image', kwargs={'pk': world.project_1.id})
        valid_png = BytesIO()
        Image.new('RGB', (1, 1)).save(valid_png, format='PNG')
        for payload in (
            {'image': SimpleUploadedFile('bad.png', b'not an image')},
            {'image': SimpleUploadedFile('tasks.json', b'[]')},
            {'image': [SimpleUploadedFile('a.jpg', b'x'), SimpleUploadedFile('b.jpg', b'x')]},
            {'image': SimpleUploadedFile('ok.png', valid_png.getvalue()), 'upload_batch': ''},
            {'image': SimpleUploadedFile('ok.png', valid_png.getvalue()), 'upload_batch': 'bad batch!'},
            {'image': SimpleUploadedFile('ok.png', valid_png.getvalue()), 'upload_batch': 'a' * 65},
            {'image': SimpleUploadedFile('ok.png', valid_png.getvalue()), 'upload_batch': ['batch-1', 'batch-2']},
            {'image': SimpleUploadedFile('ok.png', valid_png.getvalue()), 'extra': '1'},
            {'url': 'https://example.org/image.jpg'},
        ):
            self.assertEqual(self.client.post(url, payload).status_code, 400)
        self.assertEqual(self.client.post(url, [{'data': {'text': 'task'}}], format='json').status_code, 415)
        self.client.force_authenticate(world.unassigned)
        self.assertIn(self.client.post(url, {}).status_code, (403, 404))
        self.assertFalse(FileUpload.objects.filter(project=world.project_1).exists())
        self.assertFalse(Task.objects.filter(project=world.project_1).exists())

    def test_member_can_import_own_project_and_cannot_import_hidden_project(self):
        world = make_access_world()
        upload = _save_upload(world.project_1, world.creator)
        hidden = _save_upload(world.project_2, world.owner)
        self.client.force_authenticate(world.member_a)

        imported = self.client.post(
            reverse('data_import:api-projects:project-import', kwargs={'pk': world.project_1.id}),
            [{'data': {'text': 'member-import'}}],
            format='json',
        )
        reimported = self.client.post(
            reverse('data_import:api-projects:project-reimport', kwargs={'pk': world.project_1.id}),
            {'file_upload_ids': [upload.id]},
            format='json',
        )
        self.assertEqual(imported.status_code, 201, imported.content)
        self.assertEqual(reimported.status_code, 201, reimported.content)

        imports_before = ProjectImport.objects.count()
        reimports_before = ProjectReimport.objects.count()
        hidden_tasks_before = Task.objects.filter(project=world.project_2).count()

        with patch('data_import.api.start_job_async_or_sync') as enqueue:
            hidden_import = self.client.post(
                reverse('data_import:api-projects:project-import', kwargs={'pk': world.project_2.id}),
                [{'data': {'text': 'hidden-import'}}],
                format='json',
            )
            hidden_reimport = self.client.post(
                reverse('data_import:api-projects:project-reimport', kwargs={'pk': world.project_2.id}),
                {'file_upload_ids': [hidden.id]},
                format='json',
            )

        self.assertIn(hidden_import.status_code, (403, 404), hidden_import.content)
        self.assertIn(hidden_reimport.status_code, (403, 404), hidden_reimport.content)
        self.assertEqual(ProjectImport.objects.count(), imports_before)
        self.assertEqual(ProjectReimport.objects.count(), reimports_before)
        self.assertEqual(Task.objects.filter(project=world.project_2).count(), hidden_tasks_before)
        enqueue.assert_not_called()

    def test_hidden_project_uploads_cannot_be_listed_or_deleted(self):
        world = make_access_world()
        own = _save_upload(world.project_1, world.creator, name='own.json')
        hidden = _save_upload(world.project_2, world.owner, name='hidden.json')
        self.client.force_authenticate(world.member_a)

        self.assertEqual(
            self.client.get(
                reverse('data_import:api-projects:project-file-upload-list', kwargs={'pk': world.project_1.id})
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse('data_import:api:file-upload-detail', kwargs={'pk': own.id})).status_code,
            200,
        )

        hidden_list = self.client.get(
            reverse('data_import:api-projects:project-file-upload-list', kwargs={'pk': world.project_2.id})
        )
        hidden_delete = self.client.delete(
            reverse('data_import:api-projects:project-file-upload-list', kwargs={'pk': world.project_2.id}),
            {'file_upload_ids': [hidden.id]},
            format='json',
        )
        hidden_url = reverse('data_import:api:file-upload-detail', kwargs={'pk': hidden.id})
        hidden_fetch = self.client.get(hidden_url)
        hidden_detail_delete = self.client.delete(hidden_url)

        self.assertIn(hidden_list.status_code, (403, 404), hidden_list.content)
        self.assertIn(hidden_delete.status_code, (403, 404), hidden_delete.content)
        self.assertIn(hidden_fetch.status_code, (403, 404), hidden_fetch.content)
        self.assertIn(hidden_detail_delete.status_code, (403, 404), getattr(hidden_detail_delete, 'content', b''))
        self.assertTrue(FileUpload.objects.filter(id=hidden.id).exists())

    @override_settings(USE_NGINX_FOR_UPLOADS=False)
    def test_member_can_read_uploaded_files_of_visible_project_only(self):
        world = make_access_world()
        own = _save_upload(world.project_1, world.creator, name='open.json')
        hidden = _save_upload(world.project_2, world.owner, name='closed.json')
        opened = []

        def track_open(*args, **kwargs):
            opened.append(args)
            return RangedFileResponse(*args, **kwargs)

        def read_all():
            storage = self.client.get(reverse('data_import:storage-data-upload'), {'filepath': own.file.name})
            uploaded = self.client.get(_uploaded_file_url(own))
            hidden_storage = self.client.get(
                reverse('data_import:storage-data-upload'), {'filepath': hidden.file.name}
            )
            hidden_uploaded = self.client.get(_uploaded_file_url(hidden))
            return storage, uploaded, hidden_storage, hidden_uploaded

        self.client.force_authenticate(world.member_a)
        with patch('data_import.api.RangedFileResponse', side_effect=track_open):
            storage, uploaded, hidden_storage, hidden_uploaded = read_all()
        self.assertEqual(storage.status_code, 200)
        self.assertEqual(uploaded.status_code, 200)
        self.assertIn(hidden_storage.status_code, (403, 404))
        self.assertIn(hidden_uploaded.status_code, (403, 404))
        self.assertEqual(len(opened), 2)

        for user in (world.unassigned, world.outsider):
            opened.clear()
            self.client.force_authenticate(user)
            with patch('data_import.api.RangedFileResponse', side_effect=track_open):
                responses = read_all()
            for r in responses:
                self.assertIn(r.status_code, (403, 404), user)
            self.assertEqual(opened, [])

    def test_hidden_project_import_job_lists_and_details_are_denied(self):
        world = make_access_world()
        own_import = ProjectImport.objects.create(project=world.project_1)
        hidden_import = ProjectImport.objects.create(project=world.project_2)
        hidden_reimport = ProjectReimport.objects.create(project=world.project_2)
        self.client.force_authenticate(world.member_a)

        self.assertEqual(
            self.client.get(
                reverse('projects:api:project-import-list', kwargs={'pk': world.project_1.id})
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse('projects:api:project-imports', kwargs={'pk': world.project_1.id, 'import_pk': own_import.id})
            ).status_code,
            200,
        )

        hidden_list = self.client.get(reverse('projects:api:project-import-list', kwargs={'pk': world.project_2.id}))
        hidden_detail = self.client.get(
            reverse(
                'projects:api:project-imports',
                kwargs={'pk': world.project_2.id, 'import_pk': hidden_import.id},
            )
        )
        hidden_reimport_list = self.client.get(
            reverse('projects:api:project-reimport-list', kwargs={'pk': world.project_2.id})
        )
        hidden_reimport_detail = self.client.get(
            reverse(
                'projects:api:project-reimports',
                kwargs={'pk': world.project_2.id, 'reimport_pk': hidden_reimport.id},
            )
        )

        for response in (hidden_list, hidden_detail, hidden_reimport_list, hidden_reimport_detail):
            self.assertIn(response.status_code, (403, 404), response.content)

    def test_member_can_import_predictions_on_own_project_and_not_hidden_project(self):
        world = make_access_world()
        task = TaskFactory(project=world.project_1, data={'text': 'visible'})
        hidden_task = TaskFactory(project=world.project_2, data={'text': 'hidden'})
        self.client.force_authenticate(world.member_a)
        payload = [{'result': [], 'score': 0.5, 'model_version': 'member', 'task': task.id}]
        hidden_payload = [{'result': [], 'score': 0.5, 'model_version': 'member', 'task': hidden_task.id}]

        imported = self.client.post(
            reverse('data_import:api-projects:project-import-predictions', kwargs={'pk': world.project_1.id}),
            payload,
            format='json',
        )
        self.assertEqual(imported.status_code, 201, imported.content)

        hidden_before = Prediction.objects.filter(task=hidden_task).count()
        with patch('data_import.api.start_job_async_or_sync') as enqueue:
            hidden = self.client.post(
                reverse('data_import:api-projects:project-import-predictions', kwargs={'pk': world.project_2.id}),
                hidden_payload,
                format='json',
            )

        self.assertIn(hidden.status_code, (403, 404), hidden.content)
        self.assertEqual(Prediction.objects.filter(task=hidden_task).count(), hidden_before)
        enqueue.assert_not_called()
