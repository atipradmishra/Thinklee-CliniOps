(() => {
  let users = [], currentId = null;
  const get = id => document.getElementById(id);
  const message = text => { get('team-message').textContent = text; };
  async function api(path, method='GET', body) {
    const response = await fetch(path, {method, cache:'no-store', headers: {
      'Content-Type':'application/json', Authorization:`Bearer ${localStorage.getItem('token')}`
    }, ...(body ? {body:JSON.stringify(body)} : {})});
    const result = await response.json().catch(()=>({}));
    if (!response.ok) throw new Error(result.message || result.error || 'Unable to complete this request.');
    return result;
  }
  function render() {
    const term=get('team-search').value.trim().toLowerCase();
    const matching=users.filter(user=>`${user.first_name} ${user.last_name} ${user.email}`.toLowerCase().includes(term));
    const body=get('team-users');body.replaceChildren();get('team-empty').hidden=matching.length>0;
    matching.forEach(user=>{
      const row=document.createElement('tr');row.className='border-b';
      const identity=document.createElement('td');identity.className='p-3';
      const name=document.createElement('strong');name.textContent=`${user.first_name} ${user.last_name}`.trim() || user.email;
      const email=document.createElement('p');email.textContent=user.email;email.className='text-gray-500 mt-1';identity.append(name,email);row.append(identity);
      const roleCell=document.createElement('td');roleCell.className='p-3';
      const select=document.createElement('select');select.className='border rounded-lg p-2';select.setAttribute('aria-label',`Role for ${user.email}`);
      [['member','Member'],['admin','Organization Admin']].forEach(([value,label])=>{const option=document.createElement('option');option.value=value;option.textContent=label;select.append(option);});
      select.value=user.role;select.disabled=user.id===currentId;roleCell.append(select);row.append(roleCell);
      const status=document.createElement('td');status.className='p-3';status.textContent=user.status==='pending'?'Pending first sign-in':user.status;row.append(status);
      const actions=document.createElement('td');actions.className='p-3';
      if(user.id===currentId){actions.textContent='Your account';}
      else {
        const save=document.createElement('button');save.className='text-purple-700 font-semibold p-2';save.textContent='Save role';
        const toggle=document.createElement('button');toggle.className='font-semibold p-2';toggle.textContent=user.status==='disabled'?'Restore access':'Disable access';
        async function change(payload,confirmText){
          if(!window.confirm(confirmText))return;
          save.disabled=toggle.disabled=true;
          try{const result=await api(`/api/org/users/${user.id}`,'PUT',payload);await load();message(result.message);}
          catch(error){message(error.message);save.disabled=toggle.disabled=false;}
        }
        save.onclick=()=>change({role:select.value},`Change the role for ${user.email}?`);
        toggle.onclick=()=>change({status:user.status==='disabled'?'active':'disabled'},`${toggle.textContent} for ${user.email}?`);
        actions.append(save,toggle);
      }
      row.append(actions);body.append(row);
    });
  }
  async function load(){
    const result=await api('/api/org/users');users=result.users;currentId=result.current_user_id;render();
  }
  get('team-search').addEventListener('input',render);
  get('reload-team').onclick=()=>load().then(()=>message('Team list updated.')).catch(error=>message(error.message));
  get('new-user').onclick=()=>{get('create-user-form').reset();get('create-error').textContent='';get('create-user-dialog').showModal();};
  get('cancel-create').onclick=()=>get('create-user-dialog').close();
  get('create-user-form').onsubmit=async event=>{
    event.preventDefault();const button=get('submit-create');button.disabled=true;
    try{
      const result=await api('/api/org/users','POST',Object.fromEntries(new FormData(event.target)));
      get('create-user-dialog').close();
      get('new-credentials').value=`Sign in: ${location.origin}${result.login_path}\nEmail: ${result.email}\nTemporary password: ${result.temporary_password}`;
      get('copy-credentials').textContent='Copy credentials';
      get('credential-email-status').textContent=result.message;
      get('credentials-dialog').showModal();
      try {await load();} catch(error){message(error.message);}
    }catch(error){get('create-error').textContent=error.message;}
    finally{button.disabled=false;}
  };
  get('close-credentials').onclick=()=>get('credentials-dialog').close();
  get('credentials-dialog').addEventListener('close',()=>{get('new-credentials').value='';});
  get('copy-credentials').onclick=async()=>{
    try{await navigator.clipboard.writeText(get('new-credentials').value);get('copy-credentials').textContent='Copied';}
    catch{get('new-credentials').focus();get('new-credentials').select();}
  };
  load().catch(error=>message(error.message));
})();
