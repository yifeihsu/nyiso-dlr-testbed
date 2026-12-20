function recover(months)
% Replay all three frozen schedules and compare with the upstream AC audit.
[folder,study]=fileparts(fileparts(mfilename('fullpath')));
root=fileparts(folder);cache=fullfile(root,'tmp',study);
prior=fullfile(root,'tmp','nygrid_2025_independent_20261219');
addpath(fullfile(root,'scripts','nygrid_2025_observed_joint_20261216'));
[~,mdl,west,pjm,layout,plan]=direct_setup('locked');
ctrl=dlr_control();gamma=mdl.scale_factor_gamma;
terms=readtable(fullfile(root,'output','nygrid_2025_acpf_profile_audit','alignment','interface_operator_terms.csv'),'TextType','string');
states=["pre_may","may21","may30","post_dover"];H=cell(4,1);
for k=1:4
 tt=terms(terms.state==states(k),:);
 H{k}=sparse(tt.interface_index,tt.first_runtime_branch_row,tt.coefficient,7,size(mdl.templates{k}.branch,1));
end
for arm=["units","units0","units1"]
 tag=char(arm);src=fullfile(prior,[tag '.mat']);hash=nylatest_file_sha256(src);
 p=load(src);
 assert(isequal(p.load_bus(:),plan.load_bus(:))&&isequal(p.ext_row(:),plan.ext_row(:)));
 plan.pg=p.pg;plan.pumps=p.pumps;plan.ext_delta=p.ext_delta;plan.load_delta=p.load_delta;
 for mon=months
  dest=fullfile(cache,sprintf('%s_%02d.mat',tag,mon));
  clock=tic;
  old=load(fullfile(prior,sprintf('%s_ac_%02d.mat',tag,mon)));
  assert(strcmp(old.hash,hash)&&all(old.solved))
  hrs=old.hrs;state=old.state;n=numel(hrs);
  err=zeros(n,3);current=nan(n,488);ifr=current;ito=current;loss=current;app=current;full=old.full;
  for j=1:n
   h=hrs(j);k=state(j);
   assert(mdl.axis.source_qualified(h)&&mdl.axis.state_index(h)==k)
   [m,~,policy]=direct_input(h,plan,west,pjm,layout);
   [compact,a,r,alloc,diag]=dlr_ac(m,ctrl);
   assert(~isempty(a)&&a.PF_converged&&a.AC_equation_gate&&a.loss_allocation_gate&&a.reduction_and_equation_gate)
   assert(a.passed==full(j))
   err(j,1)=max(abs(alloc.regional_import_solved_MW(:)-policy.target_NY_import(:)));
   pred=H{k}*r.branch(:,14)/gamma;
   pred(3)=pred(3)-(r.branch(90,14)+r.gen(1466,2))/gamma;
   pred(5)=pred(5)-r.gen(1466,2)/gamma;
   err(j,2)=max(abs(pred-old.pred(j,:)'));err(j,3)=max(abs(diag.VM(:)-old.vm(j,:)'));
   b=1:size(r.branch,1);c=compact.recovered_line_current_A;
   current(j,b)=c(:,3);ifr(j,b)=c(:,1);ito(j,b)=c(:,2);
   loss(j,b)=r.branch(:,14)+r.branch(:,16);
   app(j,b)=max(hypot(r.branch(:,14),r.branch(:,15)),hypot(r.branch(:,16),r.branch(:,17)));
  end
  assert(all(max(err,[],1)<[1.e-5,1.e-6,1.e-8]))
  save(dest,'hrs','state','hash','full','current','ifr','ito','loss','app','err','-v7');
  fprintf('%s m%02d verified %d, %.1fs\n',tag,mon,n,toc(clock))
 end
end
end
