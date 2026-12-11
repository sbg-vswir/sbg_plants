# admin_users.py
import boto3
import json
import os
from app.auth import get_claims, require_admin, respond, handle_error

cognito = boto3.client('cognito-idp', region_name=os.environ['AWS_REGION'])
POOL_ID = os.environ['COGNITO_USER_POOL_ID']

def handler(event, context):
    try:
        claims = get_claims(event)
        caller_groups = require_admin(claims)

        # HTTP API v2 uses requestContext.http.method instead of httpMethod
        method = event.get('requestContext', {}).get('http', {}).get('method')
        path_params = event.get('pathParameters') or {}
        username = path_params.get('username')
        group = path_params.get('group')
        body = json.loads(event.get('body') or '{}')
        path = (event.get('rawPath') or '').rstrip('/')

        if method == 'GET' and not username:
            return list_users()
        if method == 'POST' and not username:
            return create_user(body)
        if method == 'DELETE' and username and not group:
            return delete_user(username)
        if method == 'POST' and username and path.endswith('/password'):
            return reset_password(username, body, caller_groups)
        if method == 'POST' and username and not group:
            return add_to_group(username, body)
        if method == 'DELETE' and username and group:
            return remove_from_group(username, group)

        return respond(404, {'message': 'Route not found'})

    except Exception as err:
        return handle_error(err)


def list_users():
    response = cognito.list_users(UserPoolId=POOL_ID, Limit=60)
    users = []

    for user in response.get('Users', []):
        username = user['Username']
        groups_response = cognito.admin_list_groups_for_user(
            UserPoolId=POOL_ID,
            Username=username
        )
        attrs = {a['Name']: a['Value'] for a in user.get('Attributes', [])}
        users.append({
            'username': username,
            'email': attrs.get('email', ''),
            'status': user.get('UserStatus'),
            'enabled': user.get('Enabled'),
            'createdAt': user.get('UserCreateDate'),
            'groups': [g['GroupName'] for g in groups_response.get('Groups', [])]
        })

    return respond(200, users)


def create_user(body):
    username = body.get('username')
    email = body.get('email')
    temporary_password = body.get('temporaryPassword')
    groups = body.get('groups', [])

    if not all([username, email, temporary_password]):
        raise ValueError('username, email, and temporaryPassword are required')

    cognito.admin_create_user(
        UserPoolId=POOL_ID,
        Username=username,
        TemporaryPassword=temporary_password,
        MessageAction='SUPPRESS',
        UserAttributes=[
            {'Name': 'email', 'Value': email},
            {'Name': 'email_verified', 'Value': 'true'},
        ]
    )

    for group in groups:
        cognito.admin_add_user_to_group(
            UserPoolId=POOL_ID,
            Username=username,
            GroupName=group
        )

    return respond(201, {'success': True})


def delete_user(username):
    cognito.admin_delete_user(
        UserPoolId=POOL_ID,
        Username=username
    )
    return respond(200, {'success': True})


def add_to_group(username, body):
    group = body.get('group')
    if not group:
        raise ValueError('group is required')

    cognito.admin_add_user_to_group(
        UserPoolId=POOL_ID,
        Username=username,
        GroupName=group
    )
    return respond(200, {'success': True})


def remove_from_group(username, group):
    cognito.admin_remove_user_from_group(
        UserPoolId=POOL_ID,
        Username=username,
        GroupName=group
    )
    return respond(200, {'success': True})


def reset_password(username, body, caller_groups):
    """
    Give the user a temporary password. Permanent=False puts them in
    FORCE_CHANGE_PASSWORD, so the hosted login makes them choose a new one
    on their next sign-in (same flow as a newly created user). No email is
    sent; the admin passes the temporary password on themselves.
    """
    temporary_password = body.get('temporaryPassword')
    if not temporary_password:
        raise ValueError('temporaryPassword is required')

    # Resetting someone's password lets you sign in as them, so only a
    # superadmin may reset an admin or superadmin; admins reset regular users.
    if 'superadmins' not in caller_groups:
        try:
            target = cognito.admin_list_groups_for_user(UserPoolId=POOL_ID, Username=username)
        except cognito.exceptions.UserNotFoundException:
            raise ValueError(f"User '{username}' not found")
        target_groups = {g['GroupName'] for g in target.get('Groups', [])}
        if target_groups & {'admins', 'superadmins'}:
            raise PermissionError('Only superadmins can reset the password of an admin or superadmin')

    try:
        cognito.admin_set_user_password(
            UserPoolId=POOL_ID,
            Username=username,
            Password=temporary_password,
            Permanent=False,
        )
    except cognito.exceptions.InvalidPasswordException as e:
        # e.g. too short / missing a symbol: surface Cognito's reason as a 400
        raise ValueError(e.response['Error']['Message'])
    except cognito.exceptions.UserNotFoundException:
        raise ValueError(f"User '{username}' not found")

    return respond(200, {'success': True, 'status': 'FORCE_CHANGE_PASSWORD'})

