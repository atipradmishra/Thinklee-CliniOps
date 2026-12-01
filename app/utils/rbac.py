"""Organization membership is authoritative; browser session roles are display-only."""
from functools import wraps
from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from app.extensions import db
from app.models.user import User, Role
from app.models.organization import OrganizationMember, Organization

ORG_ROLES = {'admin': 'org_admin', 'member': 'org_user', 'user': 'org_user',
             'org_admin': 'org_admin', 'org_user': 'org_user'}


def membership(user):
    if not user or not user.organization_id:
        return None
    return OrganizationMember.query.filter_by(user_id=user.id, organization_id=user.organization_id).first()


def enabled(user):
    if not user or user.status not in ('active', 'pending'):
        return False
    if user.organization_id:
        org = db.session.get(Organization, user.organization_id)
        return bool(org and org.is_active and membership(user))
    return not user.org_setup_completed or user.is_super_admin()


def current_roles(user):
    roles = {role.name for role in user.roles if not role.name.startswith('org_')}
    member = membership(user)
    if member:
        roles.add(member.role)
    return roles


def set_org_role(user, member, role):
    member.role = role
    user.roles = [r for r in user.roles if not r.name.startswith('org_')]
    record = Role.query.filter_by(name=role).first()
    if not record:
        record = Role(name=role)
        db.session.add(record)
        db.session.flush()
    user.roles.append(record)


def organization_admin(fn):
    @wraps(fn)
    @jwt_required()
    def wrapped(*args, **kwargs):
        user = db.session.get(User, int(get_jwt_identity()))
        member = membership(user)
        if not enabled(user) or user.must_reset_password or not member or member.role != 'org_admin':
            return jsonify(message='Organization administrator access required'), 403
        return fn(user, member, *args, **kwargs)
    return wrapped


def register_access_checks(jwt):
    @jwt.token_in_blocklist_loader
    def revoked(header, payload):
        try:
            user = db.session.get(User, int(payload['sub']))
        except (ValueError, TypeError, KeyError):
            return True
        if not enabled(user):
            return True
        if user.must_reset_password and request.endpoint not in ('auth_bp.me',):
            return True
        return False


def organization_agent(agent_id):
    from flask import abort
    from app.models.agent import Agent
    user = db.session.get(User, int(get_jwt_identity()))
    if not enabled(user) or not user.organization_id:
        abort(403)
    return Agent.query.filter_by(id=agent_id, organization_id=user.organization_id, is_deleted=False).first()
