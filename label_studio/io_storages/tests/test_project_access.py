"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

import base64
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from io_storages.localfiles.functions import storage_directories_overlap
from io_storages.localfiles.models import LocalFilesImportStorage
from io_storages.s3.models import S3ImportStorage
from io_storages.tests.factories import S3ImportStorageFactory
from projects.tests.access_setup import make_access_world
from rest_framework.test import APITestCase

SECRET_ACCESS_KEY_ID = 'AKIA_MEMBER_SHOULD_NOT_SEE'
LOCAL_PATH_A = '/data/project-a'
LOCAL_PATH_A_CHILD = '/data/project-a/images'


def _fileuri(value):
    return base64.urlsafe_b64encode(value.encode()).decode()


class StorageAccessTests(APITestCase):
    def test_unauthorized_user_cannot_read_sync_or_validate_hidden_project_storage(self):
        world = make_access_world()
        own_storage = S3ImportStorageFactory(
            project=world.project_1,
            bucket='project-a',
            prefix='project-a/',
            aws_access_key_id=SECRET_ACCESS_KEY_ID,
        )
        hidden_storage = S3ImportStorageFactory(
            project=world.project_2,
            bucket='project-b',
            prefix='project-b/',
            aws_access_key_id=SECRET_ACCESS_KEY_ID,
            aws_secret_access_key='aws-secret-should-not-leak',
        )
        self.client.force_authenticate(world.member_a)

        self.assertEqual(
            self.client.get(reverse('storages:api:storage-s3-list') + f'?project={world.project_1.id}').status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse('storages:api:storage-s3-detail', kwargs={'pk': own_storage.id})).status_code,
            200,
        )

        with patch('io_storages.s3.models.S3ImportStorage.get_client') as get_client:
            hidden_list = self.client.get(reverse('storages:api:storage-s3-list') + f'?project={world.project_2.id}')
            hidden_detail = self.client.get(
                reverse('storages:api:storage-s3-detail', kwargs={'pk': hidden_storage.id})
            )
            hidden_sync = self.client.post(reverse('storages:api:storage-s3-sync', kwargs={'pk': hidden_storage.id}))
            hidden_validate = self.client.post(
                reverse('storages:api:storage-s3-validate'),
                {
                    'project': world.project_2.id,
                    'bucket': 'project-b',
                    'prefix': 'project-b/',
                    'aws_access_key_id': SECRET_ACCESS_KEY_ID,
                    'aws_secret_access_key': 'aws-secret-should-not-leak',
                },
                format='json',
            )
        for response in (hidden_list, hidden_detail, hidden_sync, hidden_validate):
            self.assertIn(response.status_code, (403, 404), response.content)
            self.assertNotIn(SECRET_ACCESS_KEY_ID, response.content.decode())
            self.assertNotIn('aws-secret-should-not-leak', response.content.decode())
        get_client.assert_not_called()

    def test_update_cannot_move_storage_to_another_project(self):
        world = make_access_world()
        storage = S3ImportStorageFactory(
            project=world.project_1,
            bucket='project-a',
            prefix='project-a/',
            aws_access_key_id=SECRET_ACCESS_KEY_ID,
        )
        self.client.force_authenticate(world.creator)
        response = self.client.patch(
            reverse('storages:api:storage-s3-detail', kwargs={'pk': storage.id}),
            {'project': world.project_2.id},
            format='json',
        )
        self.assertEqual(response.status_code, 400, response.content)
        storage.refresh_from_db()
        self.assertEqual(storage.project_id, world.project_1.id)
        self.assertNotIn(SECRET_ACCESS_KEY_ID, response.content.decode())

    def test_validate_cannot_move_storage_to_another_project(self):
        world = make_access_world()
        storage = S3ImportStorageFactory(
            project=world.project_1,
            bucket='project-a',
            prefix='project-a/',
            aws_access_key_id=SECRET_ACCESS_KEY_ID,
        )
        payload = {
            'id': storage.id,
            'project': world.project_2.id,
            'bucket': 'project-a',
            'prefix': 'project-a/',
        }
        self.client.force_authenticate(world.owner)
        for url in (
            reverse('storages:api:storage-s3-validate'),
            reverse('storages:api:storage-s3-list-files'),
        ):
            with (
                patch('io_storages.s3.models.S3ImportStorage.get_client') as get_client,
                patch('io_storages.s3.models.S3ImportStorage.iter_objects') as iter_objects,
            ):
                response = self.client.post(url, payload, format='json')
            self.assertEqual(response.status_code, 400, response.content)
            storage.refresh_from_db()
            self.assertEqual(storage.project_id, world.project_1.id)
            get_client.assert_not_called()
            iter_objects.assert_not_called()
            self.assertNotIn(SECRET_ACCESS_KEY_ID, response.content.decode())

    def test_overlapping_local_directories_are_rejected(self):
        world = make_access_world()
        LocalFilesImportStorage.objects.create(project=world.project_1, path=LOCAL_PATH_A)
        self.client.force_authenticate(world.owner)
        with patch('io_storages.localfiles.models.LocalFilesImportStorage.validate_connection'):
            response = self.client.post(
                reverse('storages:api:storage-localfiles-list'),
                {'project': world.project_2.id, 'path': LOCAL_PATH_A_CHILD},
                format='json',
            )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(LocalFilesImportStorage.objects.filter(path=str(Path(LOCAL_PATH_A_CHILD))).exists())
        self.assertTrue(
            LocalFilesImportStorage.objects.filter(project=world.project_1, path=str(Path(LOCAL_PATH_A))).exists()
        )

    def test_separate_local_directories_can_be_saved(self):
        world = make_access_world()
        self.client.force_authenticate(world.owner)
        with patch('io_storages.localfiles.models.LocalFilesImportStorage.validate_connection'):
            response = self.client.post(
                reverse('storages:api:storage-localfiles-list'),
                {'project': world.project_1.id, 'path': '/data/project-b'},
                format='json',
            )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(
            LocalFilesImportStorage.objects.filter(project=world.project_1, path=str(Path('/data/project-b'))).exists()
        )

    def test_storage_directory_boundaries(self):
        self.assertTrue(storage_directories_overlap(LOCAL_PATH_A, LOCAL_PATH_A_CHILD))
        self.assertTrue(storage_directories_overlap(LOCAL_PATH_A_CHILD, LOCAL_PATH_A))
        self.assertTrue(storage_directories_overlap(LOCAL_PATH_A + '/', LOCAL_PATH_A))
        self.assertFalse(storage_directories_overlap(LOCAL_PATH_A, '/data/project-a-private'))

    def test_proxy_rejects_keys_outside_prefix_before_signing(self):
        world = make_access_world()
        S3ImportStorageFactory(
            project=world.project_1,
            bucket='shared-bucket',
            prefix='project-a/',
            aws_access_key_id=SECRET_ACCESS_KEY_ID,
            aws_secret_access_key='aws-secret-should-not-leak',
        )
        self.client.force_authenticate(world.member_a)
        url = reverse('storages:project-storage-data-resolve', kwargs={'project_id': world.project_1.id})
        with patch('io_storages.s3.models.S3ImportStorage.generate_http_url') as generate_http_url:
            outside = self.client.get(url, {'fileuri': _fileuri('s3://shared-bucket/project-b/file.png')})
            traversal = self.client.get(url, {'fileuri': _fileuri('s3://shared-bucket/../secret')})
            absolute = self.client.get(url, {'fileuri': _fileuri('s3://shared-bucket//etc/passwd')})
        for response in (outside, traversal, absolute):
            self.assertIn(response.status_code, (400, 404), response.content)
            self.assertNotIn(SECRET_ACCESS_KEY_ID, response.content.decode())
        generate_http_url.assert_not_called()

    def test_local_file_requires_project_access(self):
        world = make_access_world()
        with tempfile.TemporaryDirectory() as root:
            dataset = Path(root) / 'project-a'
            dataset.mkdir()
            target = dataset / 'image.txt'
            target.write_text('local-secret-bytes', encoding='utf-8')
            LocalFilesImportStorage.objects.create(project=world.project_1, path=str(dataset), use_blob_urls=True)
            relative = target.relative_to(root).as_posix()
            url = reverse('storages:localfiles_data') + f'?d={relative}'
            with override_settings(LOCAL_FILES_SERVING_ENABLED=True, LOCAL_FILES_DOCUMENT_ROOT=root):
                self.client.force_authenticate(world.member_a)
                allowed = self.client.get(url)
                self.assertEqual(allowed.status_code, 200)
                self.assertIn(b'local-secret-bytes', b''.join(allowed.streaming_content))
                self.assertTrue(allowed.closed)
                self.client.force_authenticate(world.member_b)
                hidden = self.client.get(url)
        self.assertIn(hidden.status_code, (403, 404))
        self.assertNotIn(b'local-secret-bytes', hidden.content)

    def test_manager_can_read_storage_configuration(self):
        world = make_access_world()
        S3ImportStorage.objects.create(
            project=world.project_1,
            bucket='project-a',
            prefix='project-a/',
            aws_access_key_id=SECRET_ACCESS_KEY_ID,
        )
        self.client.force_authenticate(world.creator)
        response = self.client.get(reverse('storages:api:storage-s3-list') + f'?project={world.project_1.id}')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn(SECRET_ACCESS_KEY_ID, response.content.decode())
