"""Posting to the community feed: a bad file saves nothing, and an error never shows server details."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.siteui.models import CommunityPost


class CreatePostTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create(username='poster', email='poster@example.com'))
        self.url = reverse('siteui:community_api_create_post')

    def post(self, error):
        with patch('apps.siteui.models.CommunityPostMedia.objects.create', side_effect=error):
            return self.client.post(self.url, {
                'content': 'Hello', 'post_type': 'post', 'media_files': SimpleUploadedFile('a.png', b'x', 'image/png')})

    def test_a_bad_file_saves_nothing(self):
        r = self.post(ValidationError('Invalid or oversized image.'))
        self.assertEqual((r.status_code, r.json()), (400, {'error': 'Invalid or oversized image.'}))
        self.assertFalse(CommunityPost.objects.exists())

    def test_an_error_hides_server_details(self):
        r = self.post(RuntimeError('secret path'))
        self.assertEqual(r.status_code, 500)
        self.assertEqual(list(r.json()), ['error'])
        self.assertNotContains(r, 'secret', status_code=500)
