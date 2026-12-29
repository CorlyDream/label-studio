"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

from django.urls import reverse
from labels_manager.models import Label, LabelLink
from projects.tests.access_setup import make_access_world
from rest_framework.test import APITestCase
from tasks.models import Annotation
from tasks.tests.factories import AnnotationFactory, TaskFactory


def _choice_result(label):
    return [
        {
            'id': 'r1',
            'from_name': 'label',
            'to_name': 'text',
            'type': 'choices',
            'value': {'choices': [label]},
        }
    ]


def _annotation(project, user, label='Cat'):
    task = TaskFactory(project=project)
    return AnnotationFactory(task=task, project=project, completed_by=user, result=_choice_result(label))


def _label_payload(project, title='Cat'):
    return [{'title': title, 'value': {'choices': [title]}, 'project': project.id, 'from_name': 'label'}]


class LabelBulkUpdateAccessTests(APITestCase):
    url = None

    def setUp(self):
        self.url = reverse('labels_manager:api-labels-bulk')
        self.world = make_access_world()
        self.visible = _annotation(self.world.project_1, self.world.creator)
        self.hidden = _annotation(self.world.project_2, self.world.owner)
        self.body = {'old_label': ['Cat'], 'new_label': ['Dog']}

    def _results(self):
        return {
            'visible': Annotation.objects.get(pk=self.visible.pk).result,
            'hidden': Annotation.objects.get(pk=self.hidden.pk).result,
        }

    def test_member_and_unassigned_cannot_rewrite_a_hidden_project(self):
        before = self._results()
        for user in (self.world.member_a, self.world.unassigned):
            self.client.force_authenticate(user)
            response = self.client.post(self.url, {**self.body, 'project': self.world.project_2.id}, format='json')
            self.assertIn(response.status_code, (400, 403, 404), (user, response.content))
            self.assertEqual(self._results(), before)

    def test_without_project_unassigned_updates_nothing_and_member_updates_only_visible(self):
        before = self._results()
        for user in (self.world.unassigned, self.world.outsider):
            self.client.force_authenticate(user)
            response = self.client.post(self.url, self.body, format='json')
            self.assertEqual(response.status_code, 200, (user, response.content))
            self.assertEqual(response.json()['annotations_updated'], 0)
            self.assertEqual(self._results(), before)

        self.client.force_authenticate(self.world.member_a)
        response = self.client.post(self.url, self.body, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['annotations_updated'], 1)
        results = self._results()
        self.assertEqual(results['visible'][0]['value']['choices'], ['Dog'])
        self.assertEqual(results['hidden'][0]['value']['choices'], ['Cat'])

    def test_organization_owner_updates_every_project_and_can_name_one(self):
        self.client.force_authenticate(self.world.owner)
        response = self.client.post(self.url, {**self.body, 'project': self.world.project_2.id}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['annotations_updated'], 1)
        results = self._results()
        self.assertEqual(results['visible'][0]['value']['choices'], ['Cat'])
        self.assertEqual(results['hidden'][0]['value']['choices'], ['Dog'])


class LabelWriteAccessTests(APITestCase):
    def test_member_can_create_labels_in_own_project_and_not_hidden_project(self):
        world = make_access_world()
        self.client.force_authenticate(world.member_a)
        url = reverse('labels_manager:api-labels:label-list')

        hidden = self.client.post(url, _label_payload(world.project_2), format='json')
        self.assertIn(hidden.status_code, (400, 403, 404), hidden.content)
        self.assertEqual(LabelLink.objects.filter(project=world.project_2).count(), 0)

        allowed = self.client.post(url, _label_payload(world.project_1), format='json')
        self.assertEqual(allowed.status_code, 201, allowed.content)
        self.assertEqual(LabelLink.objects.filter(project=world.project_1).count(), 1)

    def test_unassigned_cannot_create_labels(self):
        world = make_access_world()
        self.client.force_authenticate(world.unassigned)
        response = self.client.post(
            reverse('labels_manager:api-labels:label-list'), _label_payload(world.project_1), format='json'
        )
        self.assertIn(response.status_code, (400, 403, 404), response.content)
        self.assertEqual(Label.objects.count(), 0)

    def test_member_cannot_create_label_links_in_a_hidden_project(self):
        world = make_access_world()
        label = Label.objects.create(
            title='Cat', value={'choices': ['Cat']}, created_by=world.owner, organization=world.organization
        )
        LabelLink.objects.create(project=world.project_1, label=label, from_name='label')
        self.client.force_authenticate(world.member_a)
        url = reverse('labels_manager:api-labels:label_link-list')

        hidden = self.client.post(
            url, {'project': world.project_2.id, 'label': label.id, 'from_name': 'label'}, format='json'
        )
        self.assertIn(hidden.status_code, (400, 403, 404), hidden.content)
        self.assertEqual(LabelLink.objects.filter(project=world.project_2).count(), 0)
