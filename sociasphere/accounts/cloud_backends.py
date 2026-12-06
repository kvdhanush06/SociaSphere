"""Default skills cloud backends.

Add a backend module and point SKILLS_CLOUD_BACKEND at it in settings.
The backend is expected to expose two functions::

    push_skills(user_id, json_payload) -> None
    pull_skills(user_id) -> str | None
"""

import logging

from django.conf import settings

log = logging.getLogger('sociasphere.skills')


class LocalBackend:
    """In-memory backend for development. Resets on process restart."""

    _store = {}

    @classmethod
    def push_skills(cls, user_id, payload):
        cls._store[str(user_id)] = payload
        log.debug('Skills cached locally for user %s', user_id)

    @classmethod
    def pull_skills(cls, user_id):
        return cls._store.get(str(user_id))


def push_skills(user_id, payload):
    LocalBackend.push_skills(user_id, payload)


def pull_skills(user_id):
    return LocalBackend.pull_skills(user_id)


class S3Backend:
    """S3-compatible backend for skills persistence.

    Requires boto3 and the following settings (prefixed with SKILLS_CLOUD_):
        SKILLS_CLOUD_S3_BUCKET
        SKILLS_CLOUD_S3_REGION
        AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY (or similar)
    """

    KEY_PREFIX = 'skills/'

    def __init__(self):
        import boto3
        from botocore.exceptions import ClientError

        self.s3 = boto3.client(
            's3',
            region_name=getattr(settings, 'SKILLS_CLOUD_S3_REGION', 'us-east-1'),
        )
        self.bucket = settings.SKILLS_CLOUD_S3_BUCKET
        self.ClientError = ClientError

    def push_skills(self, user_id, payload):
        key = self.KEY_PREFIX + str(user_id)
        self.s3.put_object(
            Bucket=self.bucket, Key=key, Body=payload.encode('utf-8'),
            ContentType='application/json',
        )

    def pull_skills(self, user_id):
        key = self.KEY_PREFIX + str(user_id)
        try:
            response = self.s3.get_object(Bucket=self.bucket, Key=key)
            return response['Body'].read().decode('utf-8')
        except self.ClientError as exc:
            if exc.response['Error']['Code'] == 'NoSuchKey':
                return None
            raise


def s3_push_skills(user_id, payload):
    backend = S3Backend()
    backend.push_skills(user_id, payload)


def s3_pull_skills(user_id):
    backend = S3Backend()
    return backend.pull_skills(user_id)
