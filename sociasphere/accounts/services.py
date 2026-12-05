"""Cloud sync services for profile skills.

Skills can be pushed to and pulled from a remote store so they survive
account changes and can be shared across devices. The backend is
configured with SKILLS_CLOUD_BACKEND; when unset, sync operations are
no-ops that return cleanly.
"""

import json
import logging

from django.conf import settings

log = logging.getLogger('sociasphere.skills')

SKILLS_CLOUD_BACKEND = getattr(settings, 'SKILLS_CLOUD_BACKEND', '')

# In-memory store for the local backend (dev only)
_local_skills_store = {}


def _backend():
    """Return the configured backend module, or the local backend."""
    if not SKILLS_CLOUD_BACKEND:
        # Use local in-memory backend for development
        return _local_backend
    try:
        return __import__(SKILLS_CLOUD_BACKEND, fromlist=[''])
    except ImportError as exc:
        log.warning('Skills cloud backend %s could not be imported: %s',
                    SKILLS_CLOUD_BACKEND, exc)
        return _local_backend


def _local_backend():
    """Local in-memory backend for development."""
    return None  # Will use _local_skills_store directly


def _local_push_skills(user_id, payload):
    """Push skills to local in-memory store."""
    _local_skills_store[str(user_id)] = payload
    log.debug('Skills cached locally for user %s', user_id)


def _local_pull_skills(user_id):
    """Pull skills from local in-memory store."""
    return _local_skills_store.get(str(user_id))


def sync_skills_to_cloud_service(profile):
    """Push *profile*'s skills to the cloud backend.

    Returns True when the push succeeded or the backend is absent.
    """
    backend_module = _backend()

    # Use local backend functions if no external backend
    if SKILLS_CLOUD_BACKEND == '' or backend_module is _local_backend:
        push_func = _local_push_skills
        pull_func = _local_pull_skills
    else:
        push_func = getattr(backend_module, 'push_skills', None)
        pull_func = getattr(backend_module, 'pull_skills', None)
        if push_func is None or pull_func is None:
            log.warning('Backend %s missing required functions', SKILLS_CLOUD_BACKEND)
            return True

    skills = profile.skill_list
    payload = json.dumps({'skills': skills, 'username': profile.user.username})
    try:
        push_func(profile.user.id, payload)
        profile.skills_synced_at = None
        from django.utils import timezone
        profile.skills_synced_at = timezone.now()
        profile.skills_sync_status = 'synced'
        profile.save(update_fields=['skills_synced_at', 'skills_sync_status'])
        return True
    except Exception as exc:
        log.error('Failed to sync skills for user %s: %s', profile.user_id, exc)
        profile.skills_sync_status = 'error'
        profile.save(update_fields=['skills_sync_status'])
        return False


def pull_skills_from_cloud_service(profile):
    """Pull skills from the cloud backend into *profile*.

    Returns the list of skills pulled, or the current local list on failure.
    """
    backend_module = _backend()

    # Use local backend functions if no external backend
    if SKILLS_CLOUD_BACKEND == '' or backend_module is _local_backend:
        push_func = _local_push_skills
        pull_func = _local_pull_skills
    else:
        push_func = getattr(backend_module, 'push_skills', None)
        pull_func = getattr(backend_module, 'pull_skills', None)
        if pull_func is None:
            log.warning('Backend %s missing required functions', SKILLS_CLOUD_BACKEND)
            return profile.skill_list

    try:
        payload = pull_func(profile.user.id)
        if payload is None:
            return profile.skill_list
        data = json.loads(payload)
        skills = data.get('skills', [])
        if not isinstance(skills, list):
            return profile.skill_list
        profile.skills = ', '.join(skills)
        profile.skills_synced_at = None
        from django.utils import timezone
        profile.skills_synced_at = timezone.now()
        profile.skills_sync_status = 'synced'
        profile.save(update_fields=['skills', 'skills_synced_at', 'skills_sync_status'])
        return skills
    except Exception as exc:
        log.error('Failed to pull skills for user %s: %s', profile.user_id, exc)
        profile.skills_sync_status = 'error'
        profile.save(update_fields=['skills_sync_status'])
        return profile.skill_list
