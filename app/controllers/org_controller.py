"""Tenant-scoped team administration. Account creation emails temporary sign-in credentials."""
import re
import secrets
from flask import jsonify, request, current_app
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from app.extensions import db, bcrypt
from app.models.user import User
from app.models.organization import Organization, OrganizationMember
from app.utils.email_utils import send_account_credentials
from app.utils.rbac import organization_admin, ORG_ROLES, set_org_role


def json_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError('A JSON object is required')
    return body


def selected_role(value):
    if not isinstance(value, str) or value not in ORG_ROLES:
        raise ValueError('Choose Organization Admin or Member')
    return ORG_ROLES[value]


def lock_org(member):
    # Serialize administrator changes, including on SQLite where FOR UPDATE is
    # ignored. Prevent concurrent requests from removing every administrator.
    db.session.query(Organization).filter_by(id=member.organization_id).update(
        {Organization.name: Organization.name}, synchronize_session=False)


def owned_members(admin, ids):
    if not isinstance(ids, list) or not 1 <= len(ids) <= 100 or any(type(i) is not int for i in ids):
        raise ValueError('Provide between 1 and 100 user IDs')
    members = OrganizationMember.query.filter(OrganizationMember.organization_id == admin.organization_id,
                                             OrganizationMember.user_id.in_(ids)).all()
    if len(members) != len(set(ids)):
        raise ValueError('One or more users are not in your organization')
    return members


def preserve_admins(admin, targets, role=None, deactivate=False):
    if any(m.user_id == admin.user_id for m in targets) and (deactivate or role != 'org_admin'):
        raise ValueError('You cannot remove or demote your own administrator account')
    if deactivate or role != 'org_admin':
        remaining = OrganizationMember.query.join(User).filter(
            OrganizationMember.organization_id == admin.organization_id,
            OrganizationMember.role == 'org_admin', User.status == 'active',
            OrganizationMember.user_id.notin_([m.user_id for m in targets])).count()
        if not remaining:
            raise ValueError('At least one active organization administrator must remain')


@organization_admin
def list_users(user, admin):
    members = OrganizationMember.query.join(User).filter(
        OrganizationMember.organization_id == admin.organization_id).order_by(User.id).all()
    return jsonify(current_user_id=user.id, users=[{
        'id': m.user_id, 'first_name': m.user.first_name or '', 'last_name': m.user.last_name or '',
        'email': m.user.email, 'role': 'admin' if m.role == 'org_admin' else 'member',
        'status': m.user.status, 'requires_password_change': m.user.must_reset_password
    } for m in members])


@organization_admin
def create_user(user, admin):
    try:
        data = json_body()
        email = data.get('email', '')
        if not isinstance(email, str) or len(email) > 120 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email.strip()):
            raise ValueError('Enter a valid email address')
        email = email.strip().lower()
        role = selected_role(data.get('role', 'member'))
        names = [data.get(key, '') for key in ('first_name', 'last_name')]
        if any(not isinstance(name, str) or len(name.strip()) > 30 for name in names):
            raise ValueError('Names must be text, up to 30 characters each')
        lock_org(admin)
        if User.query.filter(func.lower(User.email) == email).first():
            db.session.rollback()
            return jsonify(message='An account with that email already exists'), 409
        password = secrets.token_urlsafe(18)
        created = User(username=email, email=email, first_name=names[0].strip(), last_name=names[1].strip(),
                       password=bcrypt.generate_password_hash(password).decode('utf-8'), status='pending',
                       must_reset_password=True, org_setup_completed=True, organization_id=admin.organization_id)
        db.session.add(created)
        db.session.flush()
        member = OrganizationMember(user_id=created.id, organization_id=admin.organization_id, role=role)
        db.session.add(member)
        set_org_role(created, member, role)
        db.session.commit()
        login_url = current_app.config.get('PUBLIC_APP_URL', 'https://cliniops.cloudhubs.nl').rstrip('/') + '/auth'
        email_sent = False
        try:
            org = db.session.get(Organization, admin.organization_id)
            send_account_credentials(email, org.name, password, login_url)
            email_sent = True
        except Exception:
            # Do not log SMTP details, which can contain credentials or message bodies.
            current_app.logger.warning('New-user credential email could not be sent')
        message = ('Account created. Credentials emailed to ' + email + '.' if email_sent else
                   'Account created, but the credential email could not be sent. Copy and share these details securely; check the mail configuration.')
        response = jsonify(message=message, user_id=created.id, email_sent=email_sent,
                           email=email, temporary_password=password, login_path='/auth')
        response.headers['Cache-Control'] = 'no-store'
        return response, 201
    except ValueError as exc:
        db.session.rollback()
        return jsonify(message=str(exc)), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify(message='An account with that email already exists'), 409


def change_members(user, admin, ids, data, deactivate=False):
    try:
        lock_org(admin)
        targets = owned_members(admin, ids)
        role = selected_role(data['role']) if 'role' in data else None
        status = data.get('status')
        if status is not None and status not in ('active', 'disabled'):
            raise ValueError('Status must be active or disabled')
        deactivating = deactivate or status == 'disabled'
        if role is not None or deactivating:
            preserve_admins(admin, targets, role=role, deactivate=deactivating)
        for member in targets:
            if role:
                set_org_role(member.user, member, role)
            if deactivating:
                member.user.status = 'disabled'
            elif status == 'active':
                member.user.status = 'pending' if member.user.must_reset_password else 'active'
        db.session.commit()
        return jsonify(message='Team access updated')
    except ValueError as exc:
        db.session.rollback()
        return jsonify(message=str(exc)), 400


@organization_admin
def update_user(user, admin, user_id):
    try:
        return change_members(user, admin, [int(user_id)], json_body())
    except ValueError as exc:
        return jsonify(message=str(exc)), 400


@organization_admin
def remove_user(user, admin, user_id):
    try:
        return change_members(user, admin, [int(user_id)], {}, deactivate=True)
    except ValueError as exc:
        return jsonify(message=str(exc)), 400


@organization_admin
def bulk_update_role(user, admin):
    try:
        data = json_body()
        selected_role(data.get('role'))
        return change_members(user, admin, data.get('user_ids'), data)
    except ValueError as exc:
        return jsonify(message=str(exc)), 400


@organization_admin
def bulk_remove_users(user, admin):
    try:
        return change_members(user, admin, json_body().get('user_ids'), {}, deactivate=True)
    except ValueError as exc:
        return jsonify(message=str(exc)), 400


@organization_admin
def resend_unavailable(user, admin):
    return jsonify(message='Credentials are emailed during account creation. Bulk resending is not supported.'), 410
