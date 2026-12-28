"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

from django.urls import reverse
from projects.models import ProjectMember
from projects.tests.access_setup import make_access_world
from rest_framework.test import APITestCase
from tasks.models import Annotation, AnnotationDraft, Prediction
from tasks.tests.factories import (
    AnnotationDraftFactory,
    AnnotationFactory,
    PredictionFactory,
    TaskFactory,
)


class AnnotationAccessTests(APITestCase):
    def test_member_can_create_skip_change_and_delete_annotations_in_own_project(self):
        world = make_access_world()
        task = TaskFactory(project=world.project_1)
        skip_task = TaskFactory(project=world.project_1)
        self.client.force_authenticate(world.member_a)

        created = self.client.post(
            reverse('tasks:api:task-annotations', kwargs={'pk': task.id}),
            {'result': []},
            format='json',
        )
        self.assertEqual(created.status_code, 201, created.content)
        annotation = Annotation.objects.get(task=task)
        self.assertEqual(annotation.completed_by_id, world.member_a.id)

        skipped = self.client.post(
            reverse('tasks:api:task-annotations', kwargs={'pk': skip_task.id}),
            {'result': [], 'was_cancelled': True},
            format='json',
        )
        self.assertEqual(skipped.status_code, 201, skipped.content)
        self.assertTrue(Annotation.objects.get(task=skip_task).was_cancelled)

        other_annotation = AnnotationFactory(
            task=task,
            project=world.project_1,
            completed_by=world.member_b,
            result=[{'id': 'kept'}],
            lead_time=1.5,
        )
        url = reverse('tasks:api-annotations:annotation-detail', kwargs={'pk': other_annotation.id})
        updated = self.client.patch(url, {'result': [{'id': 'edited'}], 'lead_time': 9.5}, format='json')
        self.assertEqual(updated.status_code, 200, updated.content)
        other_annotation.refresh_from_db()
        self.assertEqual(other_annotation.completed_by_id, world.member_b.id)
        self.assertEqual(other_annotation.updated_by_id, world.member_a.id)
        self.assertEqual(other_annotation.result, [{'id': 'edited'}])

        deleted = self.client.delete(url)
        self.assertEqual(deleted.status_code, 204, deleted.content)
        self.assertFalse(Annotation.objects.filter(pk=other_annotation.id).exists())

    def test_unassigned_user_cannot_access_or_mutate_hidden_project_task_annotation_or_draft(self):
        world = make_access_world()
        task = TaskFactory(project=world.project_2)
        annotation = AnnotationFactory(
            task=task,
            project=world.project_2,
            completed_by=world.member_b,
            result=[{'id': 'kept'}],
        )
        draft = AnnotationDraftFactory(task=task, user=world.member_b, result=[{'id': 'secret'}])
        ann_url = reverse('tasks:api-annotations:annotation-detail', kwargs={'pk': annotation.id})
        draft_url = reverse('tasks:api-drafts:draft-detail', kwargs={'pk': draft.id})
        self.client.force_authenticate(world.member_a)

        self.assertIn(
            self.client.get(reverse('tasks:api:task-detail', kwargs={'pk': task.id})).status_code,
            (403, 404),
        )
        self.assertIn(
            self.client.post(
                reverse('tasks:api:task-annotations', kwargs={'pk': task.id}), {'result': []}, format='json'
            ).status_code,
            (403, 404),
        )
        self.assertIn(self.client.get(ann_url).status_code, (403, 404))
        self.assertIn(self.client.patch(ann_url, {'result': []}, format='json').status_code, (403, 404))
        self.assertIn(self.client.delete(ann_url).status_code, (403, 404))
        self.assertIn(self.client.get(draft_url).status_code, (403, 404))
        self.assertIn(self.client.patch(draft_url, {'result': []}, format='json').status_code, (403, 404))
        self.assertIn(self.client.delete(draft_url).status_code, (403, 404))
        self.assertTrue(Annotation.objects.filter(pk=annotation.id).exists())
        self.assertTrue(AnnotationDraft.objects.filter(pk=draft.id).exists())

    def test_own_draft_submission_works_for_project_member(self):
        world = make_access_world()
        task = TaskFactory(project=world.project_1)
        annotation = AnnotationFactory(
            task=task,
            project=world.project_1,
            completed_by=world.member_b,
            result=[{'id': 'kept'}],
        )
        draft = AnnotationDraftFactory(task=task, user=world.member_a, annotation=annotation, result=[{'id': 'draft'}])
        self.client.force_authenticate(world.member_a)
        response = self.client.post(
            reverse('tasks:api:task-annotations', kwargs={'pk': task.id}),
            {'result': [{'id': 'submitted'}], 'draft_id': draft.id},
            format='json',
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(AnnotationDraft.objects.filter(id=draft.id).exists())

    def test_import_keeps_historical_author_without_membership(self):
        world = make_access_world()
        self.client.force_authenticate(world.creator)
        before = ProjectMember.objects.filter(project=world.project_1, user=world.unassigned).count()
        response = self.client.post(
            reverse('data_import:api-projects:project-import', kwargs={'pk': world.project_1.id}),
            [
                {
                    'data': {'text': 'historical'},
                    'annotations': [{'completed_by': world.unassigned.id, 'result': []}],
                }
            ],
            format='json',
        )
        self.assertEqual(response.status_code, 201, response.content)
        annotation = Annotation.objects.get(project=world.project_1, completed_by=world.unassigned)
        self.assertEqual(annotation.completed_by_id, world.unassigned.id)
        membership = ProjectMember.objects.get(project=world.project_1, user=world.unassigned)
        self.assertFalse(membership.enabled)
        self.assertEqual(
            ProjectMember.objects.filter(project=world.project_1, user=world.unassigned).count(),
            before,
        )


class GroundTruthAccessTests(APITestCase):
    def setUp(self):
        self.world = make_access_world()
        self.task = TaskFactory(project=self.world.project_1)
        self.foreign = AnnotationFactory(
            task=self.task,
            completed_by=self.world.member_b,
            ground_truth=True,
            result=[{'id': 'kept'}],
        )
        self.own = AnnotationFactory(task=self.task, completed_by=self.world.member_a, ground_truth=False, result=[])
        self.detail_url = reverse('tasks:api-annotations:annotation-detail', kwargs={'pk': self.own.id})
        self.create_url = reverse('tasks:api:task-annotations', kwargs={'pk': self.task.id})
        self.client.force_authenticate(self.world.member_a)

    def test_member_can_promote_and_demote_annotation_groundtruth(self):
        promoted = self.client.patch(
            self.detail_url, {'ground_truth': True, 'result': [{'id': 'changed'}]}, format='json'
        )
        self.assertEqual(promoted.status_code, 200, promoted.content)
        self.own.refresh_from_db()
        self.foreign.refresh_from_db()
        self.assertTrue(self.own.ground_truth)
        self.assertFalse(self.foreign.ground_truth)
        self.assertEqual(self.own.result, [{'id': 'changed'}])

        demoted = self.client.patch(self.detail_url, {'ground_truth': False}, format='json')
        self.assertEqual(demoted.status_code, 200, demoted.content)
        self.own.refresh_from_db()
        self.assertFalse(self.own.ground_truth)

    def test_member_can_create_groundtruth_annotation(self):
        draft = AnnotationDraftFactory(task=self.task, user=self.world.member_a, result=[])

        response = self.client.post(
            self.create_url, {'ground_truth': True, 'result': [], 'draft_id': draft.id}, format='json'
        )

        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(Annotation.objects.get(pk=response.json()['id']).ground_truth)
        self.foreign.refresh_from_db()
        self.assertFalse(self.foreign.ground_truth)
        self.assertFalse(AnnotationDraft.objects.filter(pk=draft.id).exists())


class PredictionAccessTests(APITestCase):
    def setUp(self):
        self.world = make_access_world()
        self.visible = PredictionFactory(task=TaskFactory(project=self.world.project_1), result=[{'secret': 'one'}])
        self.hidden = PredictionFactory(task=TaskFactory(project=self.world.project_2), result=[{'secret': 'two'}])
        self.list_url = reverse('tasks:api-predictions:prediction-list')

    @staticmethod
    def _ids(response):
        data = response.json()
        rows = data['results'] if isinstance(data, dict) else data
        return {row['id'] for row in rows}

    def test_member_lists_only_predictions_of_projects_they_can_open(self):
        self.client.force_authenticate(self.world.member_a)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self._ids(response), {self.visible.id})
        self.assertNotIn('two', response.content.decode())

        for params in (
            {'project': self.world.project_2.id},
            {'task__project': self.world.project_2.id},
            {'task': self.hidden.task_id},
        ):
            filtered = self.client.get(self.list_url, params)
            self.assertEqual(filtered.status_code, 200, (params, filtered.content))
            self.assertEqual(self._ids(filtered), set())
            self.assertNotIn('two', filtered.content.decode())

    def test_hidden_prediction_detail_and_writes_are_denied(self):
        self.client.force_authenticate(self.world.member_a)
        hidden_url = reverse('tasks:api-predictions:prediction-detail', kwargs={'pk': self.hidden.id})
        self.assertIn(self.client.get(hidden_url).status_code, (403, 404))
        self.assertIn(
            self.client.patch(hidden_url, {'model_version': 'forged'}, format='json').status_code, (403, 404)
        )
        self.assertIn(self.client.delete(hidden_url).status_code, (403, 404))

        hidden_task = TaskFactory(project=self.world.project_2)
        created = self.client.post(
            self.list_url, {'task': hidden_task.id, 'result': [], 'model_version': 'forged'}, format='json'
        )
        self.assertIn(created.status_code, (403, 404), created.content)
        self.assertFalse(Prediction.objects.filter(model_version='forged').exists())

        self.client.force_authenticate(self.world.unassigned)
        self.assertEqual(self._ids(self.client.get(self.list_url)), set())

    def test_member_can_create_update_and_delete_predictions_in_own_project(self):
        self.client.force_authenticate(self.world.member_a)
        own_task = TaskFactory(project=self.world.project_1)

        created = self.client.post(
            self.list_url, {'task': own_task.id, 'result': [], 'model_version': 'v1'}, format='json'
        )
        self.assertEqual(created.status_code, 201, created.content)
        pred_url = reverse('tasks:api-predictions:prediction-detail', kwargs={'pk': created.json()['id']})
        self.assertEqual(self.client.patch(pred_url, {'model_version': 'v2'}, format='json').status_code, 200)
        self.assertEqual(self.client.delete(pred_url).status_code, 204)

    def test_manager_lists_their_project_predictions_only(self):
        self.client.force_authenticate(self.world.creator)
        self.assertEqual(self._ids(self.client.get(self.list_url)), {self.visible.id})
        self.client.force_authenticate(self.world.owner)
        self.assertEqual(self._ids(self.client.get(self.list_url)), {self.visible.id, self.hidden.id})
