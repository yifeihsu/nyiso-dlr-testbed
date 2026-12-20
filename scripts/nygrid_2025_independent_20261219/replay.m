function replay(tag,months)
% Use the archived nonlinear solver, topology and eligibility mask unchanged.
[folder,study]=fileparts(fileparts(mfilename('fullpath')));
root=fileparts(folder);cache=fullfile(root,'tmp',study);
addpath(fullfile(root,'scripts','nygrid_2025_observed_joint_20261216'));
[out,mdl,west,pjm,layout,plan]=direct_setup('locked');
ctrl=dlr_control();gamma=mdl.scale_factor_gamma;
src=fullfile(cache,[tag '.mat']); hash=nylatest_file_sha256(src);
p=load(src);
assert(isequal(p.load_bus(:),plan.load_bus(:))&&isequal(p.ext_row(:),plan.ext_row(:)));
plan.pg=p.pg;plan.pumps=p.pumps;plan.ext_delta=p.ext_delta;plan.load_delta=p.load_delta;
terms=readtable(fullfile(root,'output','nygrid_2025_acpf_profile_audit','alignment','interface_operator_terms.csv'),'TextType','string');
states=["pre_may","may21","may30","post_dover"];H=cell(4,1);
for k=1:4
 tt=terms(terms.state==states(k),:);
 H{k}=sparse(tt.interface_index,tt.first_runtime_branch_row,tt.coefficient,7,size(mdl.templates{k}.branch,1));
end
for mon=months
 dest=fullfile(cache,sprintf('%s_ac_%02d.mat',tag,mon));
 clock=tic;
 old=load(fullfile(out,'monthly',sprintf('locked_%02d.mat',mon)),'hrs','state','pred','full','ctrl','audit');
 hrs=old.hrs;state=old.state;n=numel(hrs);
 assert(all(mdl.axis.source_qualified(hrs))&&isequal(old.ctrl,ctrl));
 pred=nan(n,7);solved=false(n,1);full=solved;audit=nan(n,7);vm=nan(n,148);
 adj=ismember(string(tag),["fit","warm","control","transfer"]);
 if adj
  VMall=nan(n,267);Pgen=nan(n,1466);fraction=ones(n,1);voltage_demand=nan(n,148);
  branchPF=nan(n,488);branchQF=branchPF;branchPT=branchPF;branchQT=branchPF;
 end
 for j=1:n
  h=hrs(j);k=state(j);
  [m,~,policy]=direct_input(h,plan,west,pjm,layout);
  [~,a,r,alloc,diag]=dlr_ac(m,ctrl);
  if isempty(a),fprintf('fail %d %s\n',h,diag.status);continue;end
  solved(j)=a.PF_converged&&a.AC_equation_gate&&a.loss_allocation_gate&&a.reduction_and_equation_gate;
  full(j)=a.passed;
  if ~solved(j),continue;end
  assert(max(abs(alloc.regional_import_solved_MW(:)-policy.target_NY_import(:)))<1.e-5)
  assert(max(abs(r.gen(policy.native,2)-m.gen(policy.native,2)))<1.e-5)
  pred(j,:)=H{k}*r.branch(:,14)/gamma;
  pred(j,3)=pred(j,3)-(r.branch(90,14)+r.gen(1466,2))/gamma;
  pred(j,5)=pred(j,5)-r.gen(1466,2)/gamma;
  vm(j,:)=diag.VM;
  if adj
   [ok,loc]=ismember(m.gen(:,1),mdl.retained_bus_ids);assert(all(ok));
   voltage_demand(j,:)=accumarray(loc,r.gen(:,3),[148 1]);Pgen(j,:)=r.gen(:,2);
   VMall(j,1:size(r.bus,1))=r.bus(:,8);b=1:size(r.branch,1);
   branchPF(j,b)=r.branch(:,14);branchPT(j,b)=r.branch(:,16);
   branchQF(j,b)=r.branch(:,15);branchQT(j,b)=r.branch(:,17);
  end
  audit(j,:)=[a.max_nodal_P_residual_mw a.max_nodal_Q_residual_mvar a.max_Q_bound_violation_mvar a.max_voltage_bound_violation_pu a.max_equipment_MVA_violation a.min_voltage_pu a.max_voltage_pu];
 end
 save(dest,'hrs','state','pred','solved','full','audit','hash','vm','-v7');
 if adj
  save(dest,'VMall','Pgen','fraction','voltage_demand','branchPF','branchQF','branchPT','branchQT','ctrl','-append');
 end
 fprintf('%s m%02d %d/%d passed %d in %.1fs\n',tag,mon,sum(solved),n,sum(full),toc(clock))
end
end
