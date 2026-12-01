# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import os
from unittest.mock import Mock, patch
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from plane.settings.storage import S3Storage


@pytest.mark.unit
class TestS3StorageSignedURLExpiration:
    """Test the configurable signed URL expiration in S3Storage"""

    @patch.dict(os.environ, {}, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_default_expiration_without_env_variable(self, mock_boto3):
        """Test that default expiration is 3600 seconds when env variable is not set"""
        # Mock the boto3 client
        mock_boto3.client.return_value = Mock()

        # Create S3Storage instance without SIGNED_URL_EXPIRATION env variable
        storage = S3Storage()

        # Assert default expiration is 3600
        assert storage.signed_url_expiration == 3600

    @patch.dict(os.environ, {"SIGNED_URL_EXPIRATION": "30"}, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_custom_expiration_with_env_variable(self, mock_boto3):
        """Test that expiration is read from SIGNED_URL_EXPIRATION env variable"""
        # Mock the boto3 client
        mock_boto3.client.return_value = Mock()

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=30
        storage = S3Storage()

        # Assert expiration is 30
        assert storage.signed_url_expiration == 30

    @patch.dict(os.environ, {"SIGNED_URL_EXPIRATION": "300"}, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_custom_expiration_multiple_values(self, mock_boto3):
        """Test that expiration works with different custom values"""
        # Mock the boto3 client
        mock_boto3.client.return_value = Mock()

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=300
        storage = S3Storage()

        # Assert expiration is 300
        assert storage.signed_url_expiration == 300

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_generate_presigned_post_uses_default_expiration(self, mock_boto3):
        """Test that generate_presigned_post uses the configured default expiration"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_post.return_value = {
            "url": "https://test-url.com",
            "fields": {},
        }
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance
        storage = S3Storage()

        # Call generate_presigned_post without explicit expiration
        storage.generate_presigned_post("test-object", "image/png", 1024)

        # Assert that the boto3 method was called with the default expiration (3600)
        mock_s3_client.generate_presigned_post.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_post.call_args[1]
        assert call_kwargs["ExpiresIn"] == 3600

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
            "SIGNED_URL_EXPIRATION": "60",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_generate_presigned_post_uses_custom_expiration(self, mock_boto3):
        """Test that generate_presigned_post uses custom expiration from env variable"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_post.return_value = {
            "url": "https://test-url.com",
            "fields": {},
        }
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=60
        storage = S3Storage()

        # Call generate_presigned_post without explicit expiration
        storage.generate_presigned_post("test-object", "image/png", 1024)

        # Assert that the boto3 method was called with custom expiration (60)
        mock_s3_client.generate_presigned_post.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_post.call_args[1]
        assert call_kwargs["ExpiresIn"] == 60

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_generate_presigned_url_uses_default_expiration(self, mock_boto3):
        """Test that generate_presigned_url uses the configured default expiration"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_url.return_value = "https://test-url.com"
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance
        storage = S3Storage()

        # Call generate_presigned_url without explicit expiration
        storage.generate_presigned_url("test-object")

        # Assert that the boto3 method was called with the default expiration (3600)
        mock_s3_client.generate_presigned_url.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_url.call_args[1]
        assert call_kwargs["ExpiresIn"] == 3600

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
            "SIGNED_URL_EXPIRATION": "30",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_generate_presigned_url_uses_custom_expiration(self, mock_boto3):
        """Test that generate_presigned_url uses custom expiration from env variable"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_url.return_value = "https://test-url.com"
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=30
        storage = S3Storage()

        # Call generate_presigned_url without explicit expiration
        storage.generate_presigned_url("test-object")

        # Assert that the boto3 method was called with custom expiration (30)
        mock_s3_client.generate_presigned_url.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_url.call_args[1]
        assert call_kwargs["ExpiresIn"] == 30

    @patch.dict(
        os.environ,
        {
            "AWS_ACCESS_KEY_ID": "test-key",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
            "AWS_S3_BUCKET_NAME": "test-bucket",
            "AWS_REGION": "us-east-1",
            "SIGNED_URL_EXPIRATION": "30",
        },
        clear=True,
    )
    @patch("plane.settings.storage.boto3")
    def test_explicit_expiration_overrides_default(self, mock_boto3):
        """Test that explicit expiration parameter overrides the default"""
        # Mock the boto3 client and its response
        mock_s3_client = Mock()
        mock_s3_client.generate_presigned_url.return_value = "https://test-url.com"
        mock_boto3.client.return_value = mock_s3_client

        # Create S3Storage instance with SIGNED_URL_EXPIRATION=30
        storage = S3Storage()

        # Call generate_presigned_url with explicit expiration=120
        storage.generate_presigned_url("test-object", expiration=120)

        # Assert that the boto3 method was called with explicit expiration (120)
        mock_s3_client.generate_presigned_url.assert_called_once()
        call_kwargs = mock_s3_client.generate_presigned_url.call_args[1]
        assert call_kwargs["ExpiresIn"] == 120


@pytest.mark.unit
class TestS3StorageDefaultStorage:
    """S3Storage is STORAGES["default"]; FileField saves go through S3Boto3Storage._save.

    ``__init__`` never called ``super().__init__()``, so ``location`` was missing and
    every direct file upload raised ``AttributeError: 'S3Storage' object has no
    attribute 'location'``.
    """

    @patch("plane.settings.storage.boto3")
    def test_base_storage_attributes_are_initialised(self, mock_boto3):
        mock_boto3.client.return_value = Mock()

        storage = S3Storage()

        assert storage.location == ""
        assert storage._normalize_name("ws/file.png") == "ws/file.png"

    @patch("plane.settings.storage.boto3")
    def test_filefield_uploads_carry_no_acl(self, mock_boto3, settings):
        """No ACL is sent, even when the AWS_DEFAULT_ACL setting names one."""
        settings.AWS_DEFAULT_ACL = "public-read"

        storage = S3Storage()
        upload = SimpleUploadedFile("a.png", b"x", content_type="image/png")

        assert storage.default_acl is None
        assert "ACL" not in storage._get_write_parameters("ws/a.png", upload)


@pytest.mark.unit
class TestS3StorageObjectMetadata:
    """``get_object_metadata`` returns None for a missing object without reporting it."""

    @pytest.mark.parametrize("code, logged", [("404", False), ("NoSuchKey", False), ("403", True)])
    @patch("plane.settings.storage.log_exception")
    @patch("plane.settings.storage.boto3")
    def test_missing_object_is_not_logged(self, mock_boto3, mock_log, code, logged):
        from botocore.exceptions import ClientError

        client = Mock()
        client.head_object.side_effect = ClientError({"Error": {"Code": code}}, "HeadObject")
        mock_boto3.client.return_value = client

        assert S3Storage().get_object_metadata("ws/missing.png") is None
        assert mock_log.called is logged


PUT_ENV = {
    "AWS_ACCESS_KEY_ID": "test-key",
    "AWS_SECRET_ACCESS_KEY": "test-secret",
    "AWS_S3_BUCKET_NAME": "test-bucket",
    "AWS_REGION": "auto",
    "AWS_S3_UPLOAD_METHOD": "PUT",
}


@pytest.mark.unit
class TestS3StoragePresignedPut:
    """``AWS_S3_UPLOAD_METHOD=PUT`` hands out a presigned PUT instead of a POST form (Cloudflare R2)."""

    @patch.dict(os.environ, PUT_ENV, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_put_signs_the_type_and_size(self, mock_boto3):
        client = Mock()
        client.generate_presigned_url.return_value = "https://r2.example/test-bucket/ws/a.png?X-Amz-Signature=x"
        mock_boto3.client.return_value = client

        result = S3Storage().generate_presigned_post("ws/a.png", "image/png", 1024)

        assert result == {
            "url": "https://r2.example/test-bucket/ws/a.png?X-Amz-Signature=x",
            "method": "PUT",
            "headers": {"Content-Type": "image/png"},
        }
        client.generate_presigned_post.assert_not_called()
        args, kwargs = client.generate_presigned_url.call_args
        assert args == ("put_object",)
        assert kwargs["HttpMethod"] == "PUT"
        assert kwargs["ExpiresIn"] == 3600
        assert kwargs["Params"] == {
            "Bucket": "test-bucket",
            "Key": "ws/a.png",
            "ContentType": "image/png",
            "ContentLength": 1024,
        }

    @patch.dict(os.environ, {**PUT_ENV, "AWS_S3_UPLOAD_METHOD": " put "}, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_method_setting_ignores_case_and_spaces(self, mock_boto3):
        client = Mock()
        client.generate_presigned_url.return_value = "https://r2.example/x"
        mock_boto3.client.return_value = client

        assert S3Storage().generate_presigned_post("ws/a.png", "image/png", 1024)["method"] == "PUT"

    @patch.dict(os.environ, {**PUT_ENV, "AWS_S3_UPLOAD_METHOD": "POST"}, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_post_setting_keeps_the_form(self, mock_boto3):
        client = Mock()
        client.generate_presigned_post.return_value = {"url": "https://s3.example", "fields": {}}
        mock_boto3.client.return_value = client

        assert S3Storage().generate_presigned_post("ws/a.png", "image/png", 1024) == {
            "url": "https://s3.example",
            "fields": {},
        }
        client.generate_presigned_url.assert_not_called()

    @pytest.mark.parametrize("object_name, size", [("ws/${filename}", 1024), ("ws/a.png", 0)])
    @patch.dict(os.environ, PUT_ENV, clear=True)
    @patch("plane.settings.storage.boto3")
    def test_put_refuses_what_it_cannot_sign(self, mock_boto3, object_name, size):
        client = Mock()
        mock_boto3.client.return_value = client

        assert S3Storage().generate_presigned_post(object_name, "image/png", size) is None
        client.generate_presigned_url.assert_not_called()

    @patch.dict(os.environ, PUT_ENV, clear=True)
    @patch("plane.settings.storage.log_exception")
    @patch("plane.settings.storage.boto3")
    def test_signing_error_returns_none(self, mock_boto3, mock_log):
        from botocore.exceptions import ClientError

        client = Mock()
        client.generate_presigned_url.side_effect = ClientError({"Error": {"Code": "500"}}, "PutObject")
        mock_boto3.client.return_value = client

        assert S3Storage().generate_presigned_post("ws/a.png", "image/png", 1024) is None
        mock_log.assert_called_once()

    @patch.dict(
        os.environ,
        {**PUT_ENV, "AWS_S3_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com"},
        clear=True,
    )
    def test_real_signature_binds_type_and_size(self):
        """With the real boto3, the store can refuse any other size or type: both headers are signed."""
        from urllib.parse import parse_qs, urlparse

        url = urlparse(S3Storage().generate_presigned_post("ws/a.png", "image/png", 1024)["url"])

        assert url.netloc == "account.r2.cloudflarestorage.com"
        assert url.path == "/test-bucket/ws/a.png"
        assert parse_qs(url.query)["X-Amz-SignedHeaders"] == ["content-length;content-type;host"]
