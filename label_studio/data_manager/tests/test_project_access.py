"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

import json
from types import SimpleNamespace

from data_manager.models import View
from data_manager.prepare_params import PrepareParams
from django.urls import reverse
from projects.tests.access_setup import make_access_world
from rest_framework.test import APITestCase
from tasks.models import Task
from tasks.tests.factories import TaskFactory


class DataManagerAccessTests(APITestCase):
    def test_mixed_task_ids_never_delete_tasks_from_hidden_project(self):
        world = make_access_world()
        own = TaskFactory(project=world.project_1)
        foreign = TaskFactory(project=world.project_2)
        self.client.force_authenticate(world.creator)
        url = reverse('data_manager:dm-actions')

        response = self.client.post(
            f'{url}?id=delete_tasks&project={world.project_1.id}',
            {'selectedItems': {'all': False, 'included': [own.id, foreign.id]}},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(Task.objects.filter(id=foreign.id).exists())

    def test_member_uses_own_project_data_manager_and_cannot_access_hidden_project(self):
        world = make_access_world()
        own = TaskFactory(project=world.project_1, data={'text': 'project-one-row'})
        foreign = TaskFactory(project=world.project_2, data={'text': 'project-one-row'})
        shared = View.objects.create(
            project=world.project_1,
            user=world.creator,
            data={'title': 'shared-tab'},
            order=0,
        )
        hidden_view = View.objects.create(
            project=world.project_2,
            user=world.owner,
            data={'title': 'hidden-tab'},
            order=0,
        )
        self.client.force_authenticate(world.member_a)

        columns = self.client.get(reverse('data_manager:dm-columns'), {'project': world.project_1.id})
        state = self.client.get(reverse('data_manager:dm-project'), {'project': world.project_1.id})
        views = self.client.get(reverse('data_manager:api:view-list'), {'project': world.project_1.id})
        self.assertEqual(columns.status_code, 200, columns.content)
        self.assertIn('columns', columns.json())
        self.assertEqual(state.status_code, 200, state.content)
        self.assertEqual(views.status_code, 200, views.content)
        self.assertIn(shared.id, _view_ids(views.json()))
        self.assertNotIn(hidden_view.id, _view_ids(views.json()))

        hidden_columns = self.client.get(reverse('data_manager:dm-columns'), {'project': world.project_2.id})
        hidden_state = self.client.get(reverse('data_manager:dm-project'), {'project': world.project_2.id})
        hidden_view_detail = self.client.get(
            reverse('data_manager:api:view-detail', kwargs={'pk': hidden_view.id})
        )
        self.assertIn(hidden_columns.status_code, (403, 404))
        self.assertIn(hidden_state.status_code, (403, 404))
        self.assertIn(hidden_view_detail.status_code, (403, 404))

        listed = self.client.get(
            reverse('tasks:api:task-list'),
            {
                'project': world.project_1.id,
                'query': json.dumps(
                    {
                        'filters': {
                            'conjunction': 'and',
                            'items': [
                                {
                                    'filter': 'filter:tasks:data.text',
                                    'operator': 'contains',
                                    'type': 'String',
                                    'value': 'project-one-row',
                                }
                            ],
                        }
                    }
                ),
            },
        )
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertIn(own.id, _task_ids(listed.json()))
        self.assertNotIn(foreign.id, _task_ids(listed.json()))

        request = SimpleNamespace(user=world.member_a, GET={}, data={}, query_params={})
        prepared = Task.prepared.only_filtered(
            prepare_params=PrepareParams(
                project=world.project_2.id,
                filters={
                    'conjunction': 'and',
                    'items': [
                        {
                            'filter': 'filter:tasks:data.text',
                            'operator': 'contains',
                            'type': 'String',
                            'value': 'project-one-row',
                        }
                    ],
                },
                request=request,
            )
        )
        self.assertNotIn(foreign.id, list(prepared.values_list('id', flat=True)))

        # Authorized members can use upstream views and actions inside their own project
        created = self.client.post(
            reverse('data_manager:api:view-list') + f'?project={world.project_1.id}',
            {'project': world.project_1.id, 'data': {'title': 'member-tab'}},
            format='json',
        )
        self.assertEqual(created.status_code, 201, created.content)

        # Cannot create or mutate a view for a hidden project
        hidden_create = self.client.post(
            reverse('data_manager:api:view-list') + f'?project={world.project_2.id}',
            {'project': world.project_2.id, 'data': {'title': 'forged-tab'}},
            format='json',
        )
        self.assertIn(hidden_create.status_code, (400, 403, 404))
        self.assertFalse(View.objects.filter(project=world.project_2, data__title='forged-tab').exists())

    def test_member_actions_allowed_in_own_project_and_denied_in_hidden_project(self):
        world = make_access_world()
        TaskFactory(project=world.project_1)
        hidden_task = TaskFactory(project=world.project_2)
        self.client.force_authenticate(world.member_a)
        url = reverse('data_manager:dm-actions')

        nxt = self.client.post(
            f'{url}?id=next_task&project={world.project_1.id}',
            {'selectedItems': {'all': True, 'excluded': []}},
            format='json',
        )
        self.assertEqual(nxt.status_code, 200, nxt.content)

        hidden_delete = self.client.post(
            f'{url}?id=delete_tasks&project={world.project_2.id}',
            {'selectedItems': {'all': False, 'included': [hidden_task.id]}},
            format='json',
        )
        self.assertIn(hidden_delete.status_code, (403, 404))
        self.assertTrue(Task.objects.filter(id=hidden_task.id).exists())

        hidden_form = self.client.get(
            reverse('data_manager:dm-actions-form', kwargs={'action_id': 'delete_tasks'}),
            {'project': world.project_2.id},
        )
        self.assertIn(hidden_form.status_code, (403, 404))

    def test_project_state_exposes_access_can_manage(self):
        world = make_access_world()
        url = reverse('data_manager:dm-project')

        for user, can_manage in ((world.member_a, False), (world.creator, True), (world.owner, True)):
            with self.subTest(user=user.id):
                self.client.force_authenticate(user)
                response = self.client.get(url, {'project': world.project_1.id})
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()['access'], {'can_manage': can_manage})


def _view_ids(payload):
    rows = payload['results'] if isinstance(payload, dict) and 'results' in payload else payload
    return [row['id'] for row in rows]


def _task_ids(payload):
    return [row['id'] for row in payload['tasks']]
