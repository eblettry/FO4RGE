{ forge plugin library: FO4Edit script code. forge appends a generated Initialize that calls these.
  Everything is matched by EditorID, so running it again updates records instead of duplicating
  them, and FormIDs stay stable. Results go to a text file that forge reads back. }
unit ForgePlugin;

var
  plugin, kw, menuList, subList, wrapList, wrapParent, wrapCat: IInterface;
  tabShared, tabOwner, tabIconSkip: boolean;
  placeKind, placeFile, placeHex, placeLabel: string;
  robcoSL, logSL, compNames, compCounts, seatX, seatY, seatZ, seatH, perkList, propAV, propVal: TStringList;
  problems: integer;
  resultPath, swapEdid: string;
  curSwap: IInterface;

procedure Say(s: string);
begin
  AddMessage('[forge] ' + s);
  logSL.Add(s);
end;

procedure Problem(s: string);
begin
  Inc(problems);
  Say('!! ' + s);
end;

// a file the plugin needs loaded first; never the plugin itself (a record of its own, e.g. a tab another
// project in it made, picked as the place: a plugin that is its own master makes a cycle mod managers refuse)
procedure AddMaster(fileName: string);
begin
  if SameText(fileName, GetFileName(plugin)) then Exit;
  AddMasterIfMissing(plugin, fileName);
end;

function GameMaster: IInterface;
var
  i: integer;
begin
  Result := nil;
  for i := 0 to FileCount - 1 do
    if SameText(GetFileName(FileByIndex(i)), 'Fallout4.esm') then begin
      Result := FileByIndex(i);
      Exit;
    end;
end;

function FindRec(sig, edid: string): IInterface;
var
  i: integer;
  g, r: IInterface;
begin
  Result := nil;
  for i := 0 to FileCount - 1 do begin
    g := GroupBySignature(FileByIndex(i), sig);
    if not Assigned(g) then Continue;
    r := MainRecordByEditorID(g, edid);
    if Assigned(r) then Result := r;
  end;
end;

function Own(sig, edid: string): IInterface;
begin
  Result := MainRecordByEditorID(GroupBySignature(plugin, sig), edid);
end;

// lights are copied from a vanilla one whose record type we don't know beforehand
function OwnAny(sig, edid: string): IInterface;
begin
  Result := Own(sig, edid);
  if Assigned(Result) then Exit;
  Result := Own('LIGH', edid);
  if not Assigned(Result) then Result := Own('DOOR', edid);
  if not Assigned(Result) then Result := Own('ACTI', edid);
  if not Assigned(Result) then Result := Own('MSTT', edid);
  if not Assigned(Result) then Result := Own('STAT', edid);
  if not Assigned(Result) then Result := Own('FURN', edid);
end;

function NewRec(sig, edid: string): IInterface;
var
  g: IInterface;
begin
  g := GroupBySignature(plugin, sig);
  if not Assigned(g) then g := Add(plugin, sig, True);
  Result := Add(g, sig, True);
  SetElementEditValues(Result, 'EDID', edid);
end;

function RefHex(r: IInterface): string;
begin
  Result := IntToHex(GetLoadOrderFormID(r), 8);
end;

// file-local ID as RobCo Patcher wants it (ESL plugins: the last 3 hex digits)
function LocalHex(r: IInterface): string;
begin
  if (GetLoadOrderFormID(r) shr 24) = $FE then
    Result := IntToHex(GetLoadOrderFormID(r) and $00000FFF, 1)
  else
    Result := IntToHex(GetLoadOrderFormID(r) and $00FFFFFF, 1);
end;

procedure ForgeBegin(fileName: string; esl: boolean; resPath: string);
var
  i: integer;
begin
  logSL := TStringList.Create;
  robcoSL := TStringList.Create;
  wrapList := nil; wrapParent := nil; wrapCat := nil;
  compNames := TStringList.Create;
  compCounts := TStringList.Create;
  seatX := TStringList.Create; seatY := TStringList.Create;
  seatZ := TStringList.Create; seatH := TStringList.Create;
  perkList := TStringList.Create;
  propAV := TStringList.Create; propVal := TStringList.Create;
  problems := 0;
  resultPath := resPath;
  plugin := nil;
  for i := 0 to FileCount - 1 do
    if SameText(GetFileName(FileByIndex(i)), fileName) then plugin := FileByIndex(i);
  if Assigned(plugin) then
    Say('updating ' + fileName)
  else begin
    plugin := AddNewFileName(fileName, esl);
    Say('created ' + fileName);
  end;
  if not Assigned(plugin) then begin
    Problem('could not open or create ' + fileName);
    Exit;
  end;
  if esl and not GetIsESL(plugin) then SetIsESL(plugin, True);
  AddMasterIfMissing(plugin, 'Fallout4.esm');
end;

function ForgeOK: boolean;
begin
  Result := Assigned(plugin) and (problems = 0);
end;

// ---------------------------------------------------------------- material swaps
procedure SwapBegin(edid: string);
begin
  swapEdid := edid;
  curSwap := Own('MSWP', edid);
  if not Assigned(curSwap) then curSwap := NewRec('MSWP', edid);
  RemoveElement(curSwap, 'Material Substitutions');
end;

procedure SwapPair(orig, repl: string);
var
  subs, s: IInterface;
begin
  subs := ElementByPath(curSwap, 'Material Substitutions');
  if not Assigned(subs) then begin
    subs := Add(curSwap, 'Material Substitutions', True);
    s := ElementByIndex(subs, 0);
  end else
    s := ElementAssign(subs, HighInteger, nil, False);
  SetElementEditValues(s, 'BNAM', orig);
  SetElementEditValues(s, 'SNAM', repl);
end;

procedure SwapEnd;
begin
  Say('swap ' + swapEdid + ': ' + IntToStr(ElementCount(ElementByPath(curSwap, 'Material Substitutions'))) +
      ' material(s)');
end;

// ---------------------------------------------------------------- statics
function HasKW(r: IInterface; kw: string): boolean;
var
  lst: IInterface;
  i: integer;
begin
  Result := False;
  lst := ElementByPath(r, 'KWDA');
  if not Assigned(lst) then Exit;
  for i := 0 to ElementCount(lst) - 1 do
    if SameText(EditorID(LinksTo(ElementByIndex(lst, i))), kw) then begin
      Result := True;
      Exit;
    end;
end;

// a trap copied by FO4RGE 1.1 (its scripts, keywords or sounds name a trap)
function LooksLikeTrap(r: IInterface): boolean;
var
  lst: IInterface;
  i: integer;
begin
  Result := False;
  lst := ElementByPath(r, 'VMAD\Scripts');
  for i := 0 to ElementCount(lst) - 1 do
    if Pos('trap', LowerCase(GetElementEditValues(ElementByIndex(lst, i), 'ScriptName'))) > 0 then Result := True;
  lst := ElementByPath(r, 'KWDA');
  for i := 0 to ElementCount(lst) - 1 do
    if Pos('trap', LowerCase(EditorID(LinksTo(ElementByIndex(lst, i))))) > 0 then Result := True;
  if Pos('trap', LowerCase(GetElementEditValues(r, 'DEST'))) > 0 then Result := True;
end;

// takes a keyword off a record, if it has it; True when it did
function DropKW(r: IInterface; kw: string): boolean;
var
  lst: IInterface;
  i: integer;
begin
  Result := False;
  lst := ElementByPath(r, 'KWDA');
  if not Assigned(lst) then Exit;
  for i := ElementCount(lst) - 1 downto 0 do
    if SameText(EditorID(LinksTo(ElementByIndex(lst, i))), kw) then begin
      if ElementCount(lst) = 1 then RemoveElement(r, 'KWDA')
      else RemoveByIndex(lst, i, True);
      Result := True;
      Exit;
    end;
end;

function HasWorkshopScript(r: IInterface): boolean;
var
  lst: IInterface;
  i: integer;
begin
  Result := False;
  lst := ElementByPath(r, 'VMAD\Scripts');
  if not Assigned(lst) then Exit;
  for i := 0 to ElementCount(lst) - 1 do
    if SameText(GetElementEditValues(ElementByIndex(lst, i), 'ScriptName'), 'WorkshopObjectScript') then begin
      Result := True;
      Exit;
    end;
end;

procedure MakeStatic(edid, nm, model, swap: string; useBounds: boolean; x1, y1, z1, x2, y2, z2: integer);
var
  rec, sw: IInterface;
  isNew: boolean;
  s: string;
begin
  sw := Own('ACTI', edid);
  if Assigned(sw) and HasWorkshopScript(sw) then begin
    Say('object ' + edid + ': gives nothing now, so it is a static again');
    Remove(sw);
  end;
  rec := Own('STAT', edid);
  isNew := not Assigned(rec);
  if isNew then rec := NewRec('STAT', edid);
  if useBounds then begin
    if not Assigned(ElementByPath(rec, 'OBND')) then Add(rec, 'OBND', True);
    SetElementNativeValues(rec, 'OBND\X1', x1); SetElementNativeValues(rec, 'OBND\Y1', y1);
    SetElementNativeValues(rec, 'OBND\Z1', z1); SetElementNativeValues(rec, 'OBND\X2', x2);
    SetElementNativeValues(rec, 'OBND\Y2', y2); SetElementNativeValues(rec, 'OBND\Z2', z2);
  end else if isNew then
    Problem(edid + ': new static without bounds (run the nif stage first)');
  if not Assigned(ElementByPath(rec, 'Model')) then Add(rec, 'Model', True);
  SetElementEditValues(rec, 'Model\MODL', model);
  if swap <> '' then begin
    sw := Own('MSWP', swap);
    if not Assigned(sw) then begin
      Problem(edid + ': material swap ' + swap + ' not found');
      Exit;
    end;
    if not Assigned(ElementByPath(rec, 'Model\MODS')) then Add(ElementByPath(rec, 'Model'), 'MODS', True);
    SetElementEditValues(rec, 'Model\MODS', RefHex(sw));
  end else
    RemoveElement(ElementByPath(rec, 'Model'), 'MODS');
  if not Assigned(ElementByPath(rec, 'FULL')) then Add(rec, 'FULL', True);
  SetElementEditValues(rec, 'FULL', nm);
  if isNew and not Assigned(ElementByPath(rec, 'DNAM')) then Add(rec, 'DNAM', True);
  if isNew then s := ' (new)' else s := '';
  Say('static ' + edid + ' "' + GetElementEditValues(rec, 'FULL') + '" ' + model +
      ' swap "' + GetElementEditValues(rec, 'Model\MODS') + '"' + s);
end;

// ---------------------------------------------------------------- workshop bonuses
// PropAdd('Safety|Defense', 2000): an actor value (first EditorID that exists) and value x 1000
procedure PropAdd(avs: string; v: integer);
begin
  propAV.Add(avs); propVal.Add(IntToStr(v));
end;

function FindAV(avs: string): IInterface;
var
  rest, one: string;
  k: integer;
begin
  Result := nil;
  rest := avs;
  while rest <> '' do begin
    k := Pos('|', rest);
    if k > 0 then begin
      one := Copy(rest, 1, k - 1);
      rest := Copy(rest, k + 1, Length(rest));
    end else begin
      one := rest;
      rest := '';
    end;
    Result := FindRec('AVIF', one);
    if Assigned(Result) then Exit;
  end;
end;

// the base object's Properties: what it adds to the settlement (Defense, Water...)
procedure ApplyProps(sig, edid: string; copied: boolean);
var
  rec, lst, e, av: IInterface;
  i: integer;
  s: string;
begin
  rec := OwnAny(sig, edid);
  if not Assigned(rec) then begin
    propAV.Clear; propVal.Clear;
    Exit;
  end;
  if propAV.Count = 0 then begin
    if not copied then RemoveElement(rec, 'PRPS');    // copied vanilla records keep theirs
    Exit;
  end;
  RemoveElement(rec, 'PRPS');
  lst := Add(rec, 'PRPS', True);
  propAV.Add('WorkshopResourceObject'); propVal.Add('1000');   // makes the game count it
  s := '';
  for i := 0 to propAV.Count - 1 do begin
    av := FindAV(propAV[i]);
    if not Assigned(av) then begin
      Problem(edid + ': actor value ' + propAV[i] + ' not found');
      Continue;
    end;
    AddMaster(GetFileName(GetFile(av)));
    if (ElementCount(lst) > 0) and (s = '') then e := ElementByIndex(lst, 0)
    else e := ElementAssign(lst, HighInteger, nil, False);
    SetElementEditValues(e, 'Actor Value', RefHex(av));
    SetElementNativeValues(e, 'Value', StrToInt(propVal[i]) / 1000);
    if s <> '' then s := s + ', ';
    s := s + EditorID(av) + ' ' + FloatToStr(StrToInt(propVal[i]) / 1000);
  end;
  Say(edid + ' gives: ' + s);
  propAV.Clear; propVal.Clear;
end;

// ---------------------------------------------------------------- lights
function HasAV(r: IInterface; av: string): boolean;
var
  lst: IInterface;
  i: integer;
begin
  Result := False;
  lst := ElementByPath(r, 'PRPS');
  if not Assigned(lst) then Exit;
  for i := 0 to ElementCount(lst) - 1 do
    if SameText(EditorID(LinksTo(ElementByPath(ElementByIndex(lst, i), 'Actor Value'))), av) then begin
      Result := True;
      Exit;
    end;
end;

// a vanilla light the workshop can build: the one named, else a light record that needs power
// (or doesn't), preferring one whose name has the hint in it (ceiling, lamp...)
function LightTemplate(want, hint: string; powered: boolean): IInterface;
var
  g, r, t, best: IInterface;
  j, sc, bestSc: integer;
  low: string;
begin
  Result := nil;
  if want <> '' then begin
    Result := FindRec('LIGH', want);
    if not Assigned(Result) then Result := FindRec('ACTI', want);
    if not Assigned(Result) then Result := FindRec('MSTT', want);
    if not Assigned(Result) then Problem('light to copy from, ' + want + ', not found');
    Exit;
  end;
  best := nil; bestSc := -1;
  g := GroupBySignature(GameMaster, 'COBJ');
  for j := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, j);
    if Pos('workshop_co_', LowerCase(EditorID(r))) <> 1 then Continue;
    t := LinksTo(ElementByPath(r, 'CNAM'));
    if not Assigned(t) then Continue;
    low := LowerCase(EditorID(t));
    if (Signature(t) <> 'LIGH') and (Pos('light', low) = 0) and (Pos('lamp', low) = 0) then Continue;
    sc := 0;
    if Signature(t) = 'LIGH' then sc := sc + 8;
    if HasAV(t, 'PowerRequired') = powered then sc := sc + 4;
    if (hint <> '') and (Pos(hint, low) > 0) then sc := sc + 2;
    if Assigned(ElementByPath(t, 'Model')) then sc := sc + 1;
    if sc > bestSc then begin
      best := t;
      bestSc := sc;
    end;
  end;
  Result := best;
  if not Assigned(Result) then Problem('no buildable vanilla light to copy: set "Copy from" on the object');
end;

// r, g, b, radius, fade: -1 = keep the vanilla light's value; fade is x 100
// a vehicle's own headlight beam: a copy of the workshop spotlight's light (Fallout4.esm 22B18F,
// the beam Fusion Vehicles uses) with its reach, cone and brightness changed. -1 keeps the vanilla value
procedure MakeBeam(edid: string; radius, fov, mult: integer);
var
  rec, t: IInterface;
begin
  rec := Own('LIGH', edid);
  if not Assigned(rec) then begin
    t := RecordByFormID(GameMaster, $0022B18F, True);
    if not Assigned(t) then begin
      Problem(edid + ': the vanilla spotlight beam (Fallout4.esm 22B18F) was not found');
      Exit;
    end;
    rec := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(rec) then begin
      Problem(edid + ': could not copy the vanilla spotlight beam');
      Exit;
    end;
    SetElementEditValues(rec, 'EDID', edid);
  end;
  if radius > 0 then SetElementNativeValues(rec, 'DATA\Radius', radius);
  if fov > 0 then SetElementNativeValues(rec, 'DATA\FOV', fov);
  if mult > 0 then SetElementNativeValues(rec, 'FNAM',
    GetElementNativeValues(RecordByFormID(GameMaster, $0022B18F, True), 'FNAM') * mult / 100);
  Say('beam ' + edid + ': reach ' + GetElementEditValues(rec, 'DATA\Radius') + ' units, cone '
      + GetElementEditValues(rec, 'DATA\FOV') + ' deg, brightness ' + GetElementEditValues(rec, 'FNAM'));
end;

// An explosive round for a vehicle gun: a copy of the 5mm round (the vertibird minigun's) that bursts
// on impact, with its own copy of a small vanilla explosion: the Explosive legendary's when the game
// has one by that name, else the frag grenade's. damage is the burst's, radius in game units.
function RoundExplosionTemplate: IInterface;
var
  g, r: IInterface;
  j, sc, bestSc: integer;
  low: string;
begin
  Result := nil; bestSc := 0;
  g := GroupBySignature(GameMaster, 'EXPL');
  for j := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, j);
    low := LowerCase(EditorID(r));
    sc := 0;
    if (Pos('legendary', low) > 0) and (Pos('explosive', low) > 0) then sc := 30
    else if (Pos('explosivebullet', low) > 0) or (Pos('explosiveround', low) > 0) then sc := 25
    else if (Pos('fraggrenade', low) > 0) and (Pos('mine', low) = 0) then sc := 10
    else if Pos('grenade', low) > 0 then sc := 2;
    if sc = 0 then Continue;
    if Pos('mirv', low) > 0 then sc := sc - 5;
    if Length(low) < 40 then sc := sc + 1;          // the plain one, not a variant
    if sc > bestSc then begin
      Result := r; bestSc := sc;
    end;
  end;
end;

procedure MakeRound(edid: string; damage, radius: integer);
var
  proj, expl, t, ammo: IInterface;
begin
  expl := Own('EXPL', edid + 'Explosion');
  if not Assigned(expl) then begin
    t := RoundExplosionTemplate;
    if not Assigned(t) then begin
      Problem(edid + ': no small explosion to copy in Fallout4.esm');
      Exit;
    end;
    expl := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(expl) then begin
      Problem(edid + ': could not copy ' + EditorID(t));
      Exit;
    end;
    SetElementEditValues(expl, 'EDID', edid + 'Explosion');
    Say('round ' + edid + ': its burst is a copy of ' + EditorID(t));
  end;
  SetElementNativeValues(expl, 'DATA\Damage', damage);
  SetElementNativeValues(expl, 'DATA\Outer Radius', radius);
  if Assigned(ElementByPath(expl, 'DATA\Inner Radius')) then
    SetElementNativeValues(expl, 'DATA\Inner Radius', radius div 3);
  proj := Own('PROJ', edid);
  if not Assigned(proj) then begin
    t := nil;
    ammo := RecordByFormID(GameMaster, $0001F66C, True);
    if Assigned(ammo) then t := LinksTo(ElementByPath(ammo, 'DNAM\Projectile'));
    if not Assigned(t) then begin
      Problem(edid + ': the 5mm round (Fallout4.esm 01F66C) or its projectile was not found');
      Exit;
    end;
    proj := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(proj) then begin
      Problem(edid + ': could not copy ' + EditorID(t));
      Exit;
    end;
    SetElementEditValues(proj, 'EDID', edid);
  end;
  SetElementNativeValues(proj, 'DNAM\Flags', GetElementNativeValues(proj, 'DNAM\Flags') or 2);   // Explosion
  SetElementEditValues(proj, 'DNAM\Explosion', RefHex(expl));
  Say('round ' + edid + ': explodes on impact, ' + GetElementEditValues(expl, 'DATA\Damage') + ' damage, '
      + GetElementEditValues(expl, 'DATA\Outer Radius') + ' units round');
end;

procedure MakeLight(edid, nm, model, swap, templ, hint: string; powered, useBounds: boolean;
                    x1, y1, z1, x2, y2, z2, cr, cg, cb, radius, fade: integer);
var
  rec, t, sw: IInterface;
  isNew: boolean;
  s: string;
begin
  rec := OwnAny('LIGH', edid);
  isNew := not Assigned(rec);
  if isNew then begin
    t := LightTemplate(templ, hint, powered);
    if not Assigned(t) then Exit;
    rec := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(rec) then begin
      Problem(edid + ': could not copy ' + EditorID(t));
      Exit;
    end;
    SetElementEditValues(rec, 'EDID', edid);
    s := 'no power';
    if HasAV(t, 'PowerRequired') then s := 'needs power';
    Say('light ' + edid + ': copied from ' + EditorID(t) + ' [' + Signature(t) + '], ' + s);
  end;
  if useBounds then begin
    if not Assigned(ElementByPath(rec, 'OBND')) then Add(rec, 'OBND', True);
    SetElementNativeValues(rec, 'OBND\X1', x1); SetElementNativeValues(rec, 'OBND\Y1', y1);
    SetElementNativeValues(rec, 'OBND\Z1', z1); SetElementNativeValues(rec, 'OBND\X2', x2);
    SetElementNativeValues(rec, 'OBND\Y2', y2); SetElementNativeValues(rec, 'OBND\Z2', z2);
  end;
  RemoveElement(rec, 'Model');
  Add(rec, 'Model', True);
  SetElementEditValues(rec, 'Model\MODL', model);
  if swap <> '' then begin
    sw := Own('MSWP', swap);
    if Assigned(sw) then begin
      Add(ElementByPath(rec, 'Model'), 'MODS', True);
      SetElementEditValues(rec, 'Model\MODS', RefHex(sw));
    end else Problem(edid + ': material swap ' + swap + ' not found');
  end;
  if not Assigned(ElementByPath(rec, 'FULL')) then Add(rec, 'FULL', True);
  SetElementEditValues(rec, 'FULL', nm);
  if Signature(rec) = 'LIGH' then begin
    if cr >= 0 then begin
      SetElementNativeValues(rec, 'DATA\Color\Red', cr);
      SetElementNativeValues(rec, 'DATA\Color\Green', cg);
      SetElementNativeValues(rec, 'DATA\Color\Blue', cb);
    end;
    if radius >= 0 then SetElementNativeValues(rec, 'DATA\Radius', radius);
    if fade >= 0 then begin
      if not Assigned(ElementByPath(rec, 'FNAM')) then Add(rec, 'FNAM', True);
      SetElementNativeValues(rec, 'FNAM', fade / 100);
    end;
    Say('light ' + edid + ' "' + nm + '" ' + model + ': colour ' + GetElementEditValues(rec, 'DATA\Color\Red') + ',' +
        GetElementEditValues(rec, 'DATA\Color\Green') + ',' + GetElementEditValues(rec, 'DATA\Color\Blue') +
        ', radius ' + GetElementEditValues(rec, 'DATA\Radius') + ', brightness ' + GetElementEditValues(rec, 'FNAM'));
  end else
    Say('light ' + edid + ' "' + nm + '" ' + model + ' [' + Signature(rec) + ': colour/range come from the vanilla light]');
end;

// ---------------------------------------------------------------- containers
// a vanilla container to copy sounds, flags and scripts from: the one named, else one the
// workshop can build (a footlocker if there is one)
function ContainerTemplate(want: string): IInterface;
var
  g, r, t: IInterface;
  j: integer;
begin
  Result := nil;
  if want <> '' then begin
    Result := FindRec('CONT', want);
    if not Assigned(Result) then Problem('container to copy from, ' + want + ', not found');
    Exit;
  end;
  g := GroupBySignature(GameMaster, 'COBJ');
  for j := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, j);
    if Pos('workshop_co_', LowerCase(EditorID(r))) <> 1 then Continue;
    t := LinksTo(ElementByPath(r, 'CNAM'));
    if not Assigned(t) then Continue;
    if Signature(t) <> 'CONT' then Continue;
    if not Assigned(Result) then Result := t;
    if Pos('footlocker', LowerCase(EditorID(t))) > 0 then begin
      Result := t;
      Exit;
    end;
  end;
  if not Assigned(Result) then
    Problem('no buildable vanilla container to copy: set "Copy from" on the object');
end;

procedure MakeContainer(edid, nm, model, swap, templ: string; useBounds: boolean; x1, y1, z1, x2, y2, z2: integer);
var
  rec, sw, t: IInterface;
  isNew: boolean;
  s: string;
  fl: integer;
begin
  rec := Own('CONT', edid);
  isNew := not Assigned(rec);
  if isNew then begin
    t := ContainerTemplate(templ);
    if not Assigned(t) then Exit;
    rec := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(rec) then begin
      Problem(edid + ': could not copy ' + EditorID(t));
      Exit;
    end;
    SetElementEditValues(rec, 'EDID', edid);
    Say('container ' + edid + ': sounds and settings from ' + EditorID(t));
  end;
  RemoveElement(rec, 'Items');                 // starts empty
  RemoveElement(rec, 'COCT');
  if useBounds then begin
    if not Assigned(ElementByPath(rec, 'OBND')) then Add(rec, 'OBND', True);
    SetElementNativeValues(rec, 'OBND\X1', x1); SetElementNativeValues(rec, 'OBND\Y1', y1);
    SetElementNativeValues(rec, 'OBND\Z1', z1); SetElementNativeValues(rec, 'OBND\X2', x2);
    SetElementNativeValues(rec, 'OBND\Y2', y2); SetElementNativeValues(rec, 'OBND\Z2', z2);
  end else if isNew then
    Problem(edid + ': new container without bounds (run the Model stage first)');
  RemoveElement(rec, 'Model');                 // drop the template's model data
  Add(rec, 'Model', True);
  SetElementEditValues(rec, 'Model\MODL', model);
  if swap <> '' then begin
    sw := Own('MSWP', swap);
    if not Assigned(sw) then begin
      Problem(edid + ': material swap ' + swap + ' not found');
      Exit;
    end;
    Add(ElementByPath(rec, 'Model'), 'MODS', True);
    SetElementEditValues(rec, 'Model\MODS', RefHex(sw));
  end;
  if not Assigned(ElementByPath(rec, 'FULL')) then Add(rec, 'FULL', True);
  SetElementEditValues(rec, 'FULL', nm);
  if Assigned(ElementByPath(rec, 'DATA\Flags')) then begin
    fl := GetElementNativeValues(rec, 'DATA\Flags');
    if (fl and 2) <> 0 then                    // Respawns off: player storage keeps what's put in
      SetElementNativeValues(rec, 'DATA\Flags', fl - 2);
  end;
  if isNew then s := ' (new)' else s := '';
  Say('container ' + edid + ' "' + GetElementEditValues(rec, 'FULL') + '" ' + model +
      ' swap "' + GetElementEditValues(rec, 'Model\MODS') + '"' + s);
end;

// ---------------------------------------------------------------- switches
// a vanilla power switch to copy (keywords, power connection, sounds, scripts): the one named,
// else a buildable activator with a switch model that makes no power of its own (the interior
// fuseboxes share the switch box model but are generators), best one with Switch in its EditorID
function SwitchScore(t: IInterface): integer;
var
  m, e: string;
begin
  Result := 0;
  if Signature(t) <> 'ACTI' then Exit;
  if HasAV(t, 'PowerGenerated') then Exit;
  m := LowerCase(GetElementEditValues(t, 'Model\MODL'));
  e := LowerCase(EditorID(t));
  if Pos('switch', m) = 0 then Exit;
  Result := 1;
  if Pos('switch', e) > 0 then Result := Result + 2;
  if Pos('powerswitchbox', m) > 0 then Result := Result + 1;
  if Pos('fusebox', e) > 0 then Result := Result - 2;
  if Result < 1 then Result := 1;
end;

function SwitchTemplate(want: string): IInterface;
var
  g, r, t: IInterface;
  j, best, sc: integer;
begin
  Result := nil;
  if want <> '' then begin
    Result := FindRec('ACTI', want);
    if not Assigned(Result) then Problem('switch to copy from, ' + want + ', not found');
    Exit;
  end;
  best := 0;
  g := GroupBySignature(GameMaster, 'COBJ');
  for j := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, j);
    if Pos('workshop_co_', LowerCase(EditorID(r))) <> 1 then Continue;
    t := LinksTo(ElementByPath(r, 'CNAM'));
    if not Assigned(t) then Continue;
    sc := SwitchScore(t);
    if sc > best then begin
      best := sc;
      Result := t;
    end;
  end;
  if not Assigned(Result) then
    Problem('no buildable vanilla power switch to copy: set "Copy from" on the object');
end;

procedure MakeSwitch(edid, nm, model, swap, templ: string; useBounds: boolean; x1, y1, z1, x2, y2, z2: integer);
var
  rec, sw, t: IInterface;
  isNew: boolean;
begin
  rec := Own('ACTI', edid);
  if Assigned(rec) and HasAV(rec, 'PowerGenerated') and (templ = '') then begin
    // made by an earlier FO4RGE from a fusebox, which generates power: make it again
    Say('switch ' + edid + ': was copied from a power source (it gave the settlement power); '
        + 'copying a real switch instead');
    Remove(rec);
    rec := nil;
  end;
  isNew := not Assigned(rec);
  if isNew then begin
    t := SwitchTemplate(templ);
    if not Assigned(t) then Exit;
    rec := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(rec) then begin
      Problem(edid + ': could not copy ' + EditorID(t));
      Exit;
    end;
    SetElementEditValues(rec, 'EDID', edid);
    Say('switch ' + edid + ': power, sounds and settings from ' + EditorID(t) + ' (' +
        GetElementEditValues(t, 'Model\MODL') + ')');
  end;
  if useBounds then begin
    if not Assigned(ElementByPath(rec, 'OBND')) then Add(rec, 'OBND', True);
    SetElementNativeValues(rec, 'OBND\X1', x1); SetElementNativeValues(rec, 'OBND\Y1', y1);
    SetElementNativeValues(rec, 'OBND\Z1', z1); SetElementNativeValues(rec, 'OBND\X2', x2);
    SetElementNativeValues(rec, 'OBND\Y2', y2); SetElementNativeValues(rec, 'OBND\Z2', z2);
  end else if isNew then
    Problem(edid + ': new switch without bounds (run the Model stage first)');
  RemoveElement(rec, 'Model');
  Add(rec, 'Model', True);
  SetElementEditValues(rec, 'Model\MODL', model);
  if swap <> '' then begin
    sw := Own('MSWP', swap);
    if Assigned(sw) then begin
      Add(ElementByPath(rec, 'Model'), 'MODS', True);
      SetElementEditValues(rec, 'Model\MODS', RefHex(sw));
    end else Problem(edid + ': material swap ' + swap + ' not found');
  end;
  if not Assigned(ElementByPath(rec, 'FULL')) then Add(rec, 'FULL', True);
  SetElementEditValues(rec, 'FULL', nm);
  Say('switch ' + edid + ' "' + nm + '" ' + model);
end;

// ---------------------------------------------------------------- resource objects
// An object that gives the settlement something (Defense, Water...) only counts once its
// placed reference registers with the workshop, which WorkshopObjectScript does. A static
// can't hold a script, so these are made as activators copied from a vanilla buildable
// resource object (script included), then given their own model and Properties.
// why a vanilla object won't do as a resource object to copy ('' = it will)
function ResourceReject(t: IInterface): string;
var
  m, e: string;
begin
  Result := '';
  m := LowerCase(GetElementEditValues(t, 'Model\MODL'));
  e := LowerCase(EditorID(t));
  if Signature(t) <> 'ACTI' then Result := 'not an activator'
  else if not HasWorkshopScript(t) then Result := 'no WorkshopObjectScript'
  else if HasAV(t, 'PowerRequired') or HasAV(t, 'PowerGenerated') or HasAV(t, 'PowerRadiation') then Result := 'uses power'
  else if HasKW(t, 'WorkshopWorkObject') then Result := 'needs a settler'
  else if HasKW(t, 'UnscrappableObject') then Result := 'can only be stored (a quest object?)'
  else if (Pos('trap', e) > 0) or (Pos('trap', m) > 0) or (Pos('turret', e) > 0) or LooksLikeTrap(t) then Result := 'a trap or turret';
end;

function ResourceScore(t: IInterface; want: string): integer;
var
  m: string;
begin
  // the plainest vanilla resource object: the workshop script, no power, no settler, no trap.
  // A hand water pump is the model: it counts as soon as it's placed
  Result := 0;
  if ResourceReject(t) <> '' then Exit;
  m := LowerCase(GetElementEditValues(t, 'Model\MODL'));
  Result := 1;
  if HasAV(t, 'WorkshopResourceObject') then Result := Result + 1;
  if HasAV(t, 'Water') then Result := Result + 2;
  if Pos('pump', m) > 0 then Result := Result + 2;
  if ElementCount(ElementByPath(t, 'VMAD\Scripts')) = 1 then Result := Result + 1;
  if not Assigned(ElementByPath(t, 'KWDA')) then Result := Result + 1;
  if (want <> '') and HasAV(t, want) then Result := Result + 1;
end;

function ResourceTemplate(want, wantAV: string): IInterface;
var
  g, r, t: IInterface;
  j, best, sc, shown: integer;
  why: string;
begin
  Result := nil;
  if want <> '' then begin
    Result := FindRec('ACTI', want);
    if not Assigned(Result) then Problem('object to copy from, ' + want + ', not found (it must be an activator)')
    else if not HasWorkshopScript(Result) then
      Say('!! ' + want + ' has no WorkshopObjectScript: what it gives may not count in the settlement');
    Exit;
  end;
  best := 0;
  g := GroupBySignature(GameMaster, 'COBJ');
  for j := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, j);
    if Pos('workshop_co_', LowerCase(EditorID(r))) <> 1 then Continue;
    t := LinksTo(ElementByPath(r, 'CNAM'));
    if not Assigned(t) then Continue;
    sc := ResourceScore(t, wantAV);
    if sc > best then begin
      best := sc;
      Result := t;
    end;
  end;
  if Assigned(Result) then Exit;
  // nothing fits: show what was looked at, so "Copy from" can be set
  Problem('no buildable vanilla resource object to copy: set "Copy from" on the object');
  shown := 0;
  for j := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, j);
    if Pos('workshop_co_', LowerCase(EditorID(r))) <> 1 then Continue;
    t := LinksTo(ElementByPath(r, 'CNAM'));
    if not Assigned(t) or (Signature(t) <> 'ACTI') or not Assigned(ElementByPath(t, 'PRPS')) then Continue;
    why := ResourceReject(t);
    Say('  looked at ' + EditorID(t) + ' (' + GetElementEditValues(t, 'Model\MODL') + '): ' + why);
    Inc(shown);
    if shown >= 25 then Break;
  end;
end;

// its keywords, scripts and flags, for the log: what it took over from the vanilla object
function RecordSummary(r: IInterface): string;
var
  lst: IInterface;
  i: integer;
  k, sc: string;
begin
  k := '';
  lst := ElementByPath(r, 'KWDA');
  for i := 0 to ElementCount(lst) - 1 do begin
    if k <> '' then k := k + ', ';
    k := k + EditorID(LinksTo(ElementByIndex(lst, i)));
  end;
  sc := '';
  lst := ElementByPath(r, 'VMAD\Scripts');
  for i := 0 to ElementCount(lst) - 1 do begin
    if sc <> '' then sc := sc + ', ';
    sc := sc + GetElementEditValues(ElementByIndex(lst, i), 'ScriptName');
  end;
  if k = '' then k := 'none';
  if sc = '' then sc := 'none';
  Result := 'keywords ' + k + '; scripts ' + sc + '; record flags ' + GetElementEditValues(r, 'Record Header\Record Flags')
    + '; flags ' + GetElementEditValues(r, 'FNAM');
end;

// call after PropAdd: the first value given picks the best vanilla object to copy
procedure MakeResource(edid, nm, model, swap, templ: string; useBounds: boolean; x1, y1, z1, x2, y2, z2: integer);
var
  rec, sw, t, old: IInterface;
  isNew: boolean;
  wantAV: string;
  k: integer;
begin
  old := Own('STAT', edid);
  if Assigned(old) then begin
    Say('object ' + edid + ': it gives the settlement something, so it is now an activator with the '
        + 'workshop script (a static can''t count). Scrap any placed by an earlier build and place them again');
    Remove(old);
  end;
  wantAV := '';
  if propAV.Count > 0 then begin
    wantAV := propAV[0];
    k := Pos('|', wantAV);
    if k > 0 then wantAV := Copy(wantAV, 1, k - 1);
  end;
  rec := Own('ACTI', edid);
  if Assigned(rec) and (templ = '') and ((ElementCount(ElementByPath(rec, 'VMAD\Scripts')) <> 1) or LooksLikeTrap(rec)) then begin
    Say('object ' + edid + ': was copied from a trap by the previous FO4RGE; copying a water pump instead');
    Remove(rec);
    rec := nil;
  end;
  if Assigned(rec) and not HasWorkshopScript(rec) then begin
    Remove(rec);
    rec := nil;
  end;
  isNew := not Assigned(rec);
  if isNew then begin
    t := ResourceTemplate(templ, wantAV);
    if not Assigned(t) then Exit;
    rec := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(rec) then begin
      Problem(edid + ': could not copy ' + EditorID(t));
      Exit;
    end;
    SetElementEditValues(rec, 'EDID', edid);
    Say('object ' + edid + ': workshop script and settings from ' + EditorID(t) + ' (' +
        GetElementEditValues(t, 'Model\MODL') + '), so what it gives counts in the settlement');
  end;
  // none of the vanilla object's keywords (UnscrappableObject made it store-only, quest keywords
  // could tie it to a quest) and none of its preview pose: only the workshop script and Properties
  if Assigned(ElementByPath(rec, 'KWDA')) then
    Say('object ' + edid + ': keywords taken over from the vanilla object removed (' +
        RecordSummary(rec) + '), so it can be scrapped');
  RemoveElement(rec, 'KWDA');
  RemoveElement(rec, 'KSIZ');
  RemoveElement(rec, 'PTRN');
  // its own look and feel: no sounds, activate text or water from the object it was copied from
  RemoveElement(rec, 'SNAM');
  RemoveElement(rec, 'VNAM');
  RemoveElement(rec, 'ATTX');
  RemoveElement(rec, 'WNAM');
  if useBounds then begin
    if not Assigned(ElementByPath(rec, 'OBND')) then Add(rec, 'OBND', True);
    SetElementNativeValues(rec, 'OBND\X1', x1); SetElementNativeValues(rec, 'OBND\Y1', y1);
    SetElementNativeValues(rec, 'OBND\Z1', z1); SetElementNativeValues(rec, 'OBND\X2', x2);
    SetElementNativeValues(rec, 'OBND\Y2', y2); SetElementNativeValues(rec, 'OBND\Z2', z2);
  end else if isNew then
    Problem(edid + ': new object without bounds (run the Model stage first)');
  RemoveElement(rec, 'Model');
  Add(rec, 'Model', True);
  SetElementEditValues(rec, 'Model\MODL', model);
  if swap <> '' then begin
    sw := Own('MSWP', swap);
    if Assigned(sw) then begin
      Add(ElementByPath(rec, 'Model'), 'MODS', True);
      SetElementEditValues(rec, 'Model\MODS', RefHex(sw));
    end else Problem(edid + ': material swap ' + swap + ' not found');
  end;
  if not Assigned(ElementByPath(rec, 'FULL')) then Add(rec, 'FULL', True);
  SetElementEditValues(rec, 'FULL', nm);
  Say('resource object ' + edid + ' "' + nm + '" ' + model);
  Say('  ' + edid + ' carries: ' + RecordSummary(rec));
end;

// ---------------------------------------------------------------- doors
// a vanilla door to copy (open/close sounds, flags): the one named, else a buildable single door
// (not a double, sliding or garage door unless nothing else is buildable)
function DoorScore(t: IInterface): integer;
var
  m, e: string;
begin
  Result := 0;
  if Signature(t) <> 'DOOR' then Exit;
  m := LowerCase(GetElementEditValues(t, 'Model\MODL'));
  e := LowerCase(EditorID(t));
  Result := 3;
  if Pos('door', m) > 0 then Result := Result + 1;
  if (Pos('double', e + m) > 0) or (Pos('garage', e + m) > 0) or (Pos('sliding', e + m) > 0) or
     (Pos('gate', e + m) > 0) then Result := Result - 2;
end;

function DoorTemplate(want: string; garage: boolean): IInterface;
var
  g, r, t: IInterface;
  j, best, sc: integer;
  m: string;
begin
  Result := nil;
  if want <> '' then begin
    Result := FindRec('DOOR', want);
    if not Assigned(Result) then Problem('door to copy from, ' + want + ', not found');
    Exit;
  end;
  if garage then begin              // garage doors aren't buildable in vanilla: the game's own one
    best := 0;
    g := GroupBySignature(GameMaster, 'DOOR');
    for j := 0 to ElementCount(g) - 1 do begin
      t := ElementByIndex(g, j);
      m := LowerCase(GetElementEditValues(t, 'Model\MODL'));
      sc := 0;
      if Pos('garage', m) > 0 then sc := 1;
      if Pos('doorgarage', m) > 0 then sc := 2;
      if Pos('doorgaragedeco01', m) > 0 then sc := 3;
      if sc > best then begin
        best := sc;
        Result := t;
      end;
    end;
    if Assigned(Result) then Exit;
  end;
  best := 0;
  g := GroupBySignature(GameMaster, 'COBJ');
  for j := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, j);
    if Pos('workshop_co_', LowerCase(EditorID(r))) <> 1 then Continue;
    t := LinksTo(ElementByPath(r, 'CNAM'));
    if not Assigned(t) then Continue;
    sc := DoorScore(t);
    if sc > best then begin
      best := sc;
      Result := t;
    end;
  end;
  if not Assigned(Result) then
    Problem('no buildable vanilla door to copy: set "Copy from" on the object');
end;

procedure MakeDoor(edid, nm, model, swap, templ: string; garage, useBounds: boolean; x1, y1, z1, x2, y2, z2: integer);
var
  rec, sw, t: IInterface;
  isNew: boolean;
begin
  rec := Own('DOOR', edid);
  isNew := not Assigned(rec);
  if isNew then begin
    t := DoorTemplate(templ, garage);
    if not Assigned(t) then Exit;
    rec := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(rec) then begin
      Problem(edid + ': could not copy ' + EditorID(t));
      Exit;
    end;
    SetElementEditValues(rec, 'EDID', edid);
    Say('door ' + edid + ': sounds and settings from ' + EditorID(t) + ' (' +
        GetElementEditValues(t, 'Model\MODL') + ')');
  end;
  if useBounds then begin
    if not Assigned(ElementByPath(rec, 'OBND')) then Add(rec, 'OBND', True);
    SetElementNativeValues(rec, 'OBND\X1', x1); SetElementNativeValues(rec, 'OBND\Y1', y1);
    SetElementNativeValues(rec, 'OBND\Z1', z1); SetElementNativeValues(rec, 'OBND\X2', x2);
    SetElementNativeValues(rec, 'OBND\Y2', y2); SetElementNativeValues(rec, 'OBND\Z2', z2);
  end else if isNew then
    Problem(edid + ': new door without bounds (run the Model stage first)');
  RemoveElement(rec, 'Model');
  Add(rec, 'Model', True);
  SetElementEditValues(rec, 'Model\MODL', model);
  if swap <> '' then begin
    sw := Own('MSWP', swap);
    if Assigned(sw) then begin
      Add(ElementByPath(rec, 'Model'), 'MODS', True);
      SetElementEditValues(rec, 'Model\MODS', RefHex(sw));
    end else Problem(edid + ': material swap ' + swap + ' not found');
  end;
  if not Assigned(ElementByPath(rec, 'FULL')) then Add(rec, 'FULL', True);
  SetElementEditValues(rec, 'FULL', nm);
  Say('door ' + edid + ' "' + nm + '" ' + model);
end;

// ---------------------------------------------------------------- furniture
// seats come in as whole numbers (hundredths of a game unit, ten-thousandths of a radian) so
// no decimal comma or point can be misread
procedure SeatAdd(x, y, z, h: integer);
begin
  seatX.Add(IntToStr(x)); seatY.Add(IntToStr(y)); seatZ.Add(IntToStr(z)); seatH.Add(IntToStr(h));
end;

function FirstMarkerType(r: IInterface): integer;
var
  a: IInterface;
begin
  Result := -1;
  a := ElementByPath(r, 'Marker Entry Points');
  if Assigned(a) and (ElementCount(a) > 0) then
    Result := GetElementNativeValues(ElementByIndex(a, 0), 'Type');
end;

// sleep furniture: the 'Is Sleep Furniture' flag (top bit of MNAM), a Lay marker, or a bed-like name
function IsBedLike(t: IInterface): boolean;
var
  mn: Variant;
  low: string;
begin
  Result := FirstMarkerType(t) = 2;
  if Result then Exit;
  if Assigned(ElementByPath(t, 'MNAM')) then begin
    mn := GetElementNativeValues(t, 'MNAM');
    Result := (mn < 0) or (mn >= 2147483648.0);
    if Result then Exit;
  end;
  low := LowerCase(EditorID(t));
  Result := (Pos('bed', low) > 0) or (Pos('sleepingbag', low) > 0) or (Pos('mattress', low) > 0);
end;

// a vanilla chair (mtype 1 = Sit) or bed (2 = Lay) the workshop can build: the one named,
// else one whose first marker is of that type (a chair, or a raised bed, if there is one)
function FurnitureTemplate(want: string; mtype: integer): IInterface;
var
  g, r, t: IInterface;
  j: integer;
  low: string;
begin
  Result := nil;
  if want <> '' then begin
    Result := FindRec('FURN', want);
    if not Assigned(Result) then Problem('furniture to copy from, ' + want + ', not found');
    Exit;
  end;
  g := GroupBySignature(GameMaster, 'COBJ');
  for j := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, j);
    if Pos('workshop_co_', LowerCase(EditorID(r))) <> 1 then Continue;
    t := LinksTo(ElementByPath(r, 'CNAM'));
    if not Assigned(t) then Continue;
    if Signature(t) <> 'FURN' then Continue;
    if (mtype = 2) and not IsBedLike(t) then Continue;
    if (mtype <> 2) and (FirstMarkerType(t) <> mtype) then Continue;
    if not Assigned(Result) then Result := t;
    low := LowerCase(EditorID(t));
    if (mtype = 1) and (Pos('chair', low) > 0) then begin
      Result := t;
      Exit;
    end;
    if (mtype = 2) and (Pos('bed', low) > 0) and (Pos('sleepingbag', low) = 0) and (Pos('mattress', low) = 0)
       and (Pos('bunk', low) = 0) and (Pos('double', low) = 0) then begin
      Result := t;
      Exit;
    end;
  end;
  if (not Assigned(Result)) and (mtype = 2) then begin   // no buildable one: any vanilla bed
    g := GroupBySignature(GameMaster, 'FURN');
    for j := 0 to ElementCount(g) - 1 do begin
      t := ElementByIndex(g, j);
      low := LowerCase(EditorID(t));
      if IsBedLike(t) and (Pos('bed', low) > 0) and (Pos('npc', low) = 0) then begin
        Result := t;
        Break;
      end;
    end;
  end;
  if not Assigned(Result) then begin
    if mtype = 2 then Problem('no buildable vanilla bed to copy: set "Copy from" on the object')
    else Problem('no buildable vanilla chair to copy: set "Copy from" on the object');
  end;
end;

// a list with exactly n entries; path is its name, sig what adds one
function SizeList(rec: IInterface; path, sig: string; n: integer): IInterface;
begin
  Result := ElementByPath(rec, path);
  if not Assigned(Result) then begin
    if n = 0 then Exit;
    Add(rec, sig, True);
    Result := ElementByPath(rec, path);
  end;
  if not Assigned(Result) then Exit;
  while ElementCount(Result) > n do RemoveByIndex(Result, ElementCount(Result) - 1, True);
  while ElementCount(Result) < n do ElementAssign(Result, HighInteger, nil, False);
end;

procedure MakeFurniture(edid, nm, model, swap, templ: string; useBounds: boolean; x1, y1, z1, x2, y2, z2, mtype: integer);
var
  rec, sw, t, lst, e: IInterface;
  isNew: boolean;
  s: string;
  i, n, bits, b, kwid: integer;
  mn, hiFlags: Variant;
  entry, etypes: integer;
  tz: double;
  what: string;
begin
  n := seatX.Count;
  if n = 0 then begin
    Problem(edid + ': no seats (run the Model stage first)');
    Exit;
  end;
  rec := Own('FURN', edid);
  isNew := not Assigned(rec);
  if isNew then begin
    t := FurnitureTemplate(templ, mtype);
    if not Assigned(t) then Exit;
    rec := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(rec) then begin
      Problem(edid + ': could not copy ' + EditorID(t));
      Exit;
    end;
    SetElementEditValues(rec, 'EDID', edid);
    Say('furniture ' + edid + ': animations and settings from ' + EditorID(t));
  end;
  if useBounds then begin
    if not Assigned(ElementByPath(rec, 'OBND')) then Add(rec, 'OBND', True);
    SetElementNativeValues(rec, 'OBND\X1', x1); SetElementNativeValues(rec, 'OBND\Y1', y1);
    SetElementNativeValues(rec, 'OBND\Z1', z1); SetElementNativeValues(rec, 'OBND\X2', x2);
    SetElementNativeValues(rec, 'OBND\Y2', y2); SetElementNativeValues(rec, 'OBND\Z2', z2);
  end else if isNew then
    Problem(edid + ': new furniture without bounds (run the Model stage first)');
  RemoveElement(rec, 'Model');
  Add(rec, 'Model', True);
  SetElementEditValues(rec, 'Model\MODL', model);
  if swap <> '' then begin
    sw := Own('MSWP', swap);
    if not Assigned(sw) then begin
      Problem(edid + ': material swap ' + swap + ' not found');
      Exit;
    end;
    Add(ElementByPath(rec, 'Model'), 'MODS', True);
    SetElementEditValues(rec, 'Model\MODS', RefHex(sw));
  end;
  if not Assigned(ElementByPath(rec, 'FULL')) then Add(rec, 'FULL', True);
  SetElementEditValues(rec, 'FULL', nm);
  // the sit animation keyword the vanilla chair uses, for every seat
  kwid := 0;
  lst := ElementByPath(rec, 'SNAM');
  if Assigned(lst) and (ElementCount(lst) > 0) then
    kwid := GetElementNativeValues(ElementByIndex(lst, 0), 'Keyword');
  // which seats are active (low bits); keep the chair's other flags
  bits := 0; b := 1;
  for i := 1 to n do begin
    bits := bits + b;
    b := b * 2;
  end;
  if not Assigned(ElementByPath(rec, 'MNAM')) then Add(rec, 'MNAM', True);
  mn := GetElementNativeValues(rec, 'MNAM');
  hiFlags := mn - (mn mod 4194304);                   // bits 22+ are flags, not seats
  SetElementNativeValues(rec, 'MNAM', hiFlags + bits);
  lst := SizeList(rec, 'Markers', 'ENAM', n);
  for i := 0 to n - 1 do
    if Assigned(lst) then begin
      e := ElementByIndex(lst, i);
      SetElementNativeValues(e, 'ENAM', i);
      if Assigned(ElementByPath(e, 'NAM0')) then SetElementNativeValues(e, 'NAM0\Disabled Points', 0);
    end;
  // what the copied vanilla bed uses for its first marker: how you get in, and how high you lie
  entry := 1; etypes := 1; tz := 0;
  if mtype = 2 then begin
    entry := 12;                                       // Left + Right
    lst := ElementByPath(rec, 'Marker Entry Points');
    if Assigned(lst) and (ElementCount(lst) > 0) then
      if GetElementNativeValues(ElementByIndex(lst, 0), 'Entry Points') <> 0 then
        entry := GetElementNativeValues(ElementByIndex(lst, 0), 'Entry Points');
    lst := ElementByPath(rec, 'SNAM');
    if Assigned(lst) and (ElementCount(lst) > 0) then begin
      tz := GetElementNativeValues(ElementByIndex(lst, 0), 'Offset Z');
      if Assigned(ElementByPath(ElementByIndex(lst, 0), 'Entry Types')) then
        etypes := GetElementNativeValues(ElementByIndex(lst, 0), 'Entry Types');
      if etypes = 0 then etypes := entry;
    end;
  end;
  if mtype = 3 then begin                            // a vehicle (Fusion Vehicles): from every side
    entry := 15;                                       // Front + Behind + Right + Left
    etypes := 15;
  end;
  lst := SizeList(rec, 'Marker Entry Points', 'FNPR', n);
  for i := 0 to n - 1 do begin
    e := ElementByIndex(lst, i);
    if mtype = 3 then SetElementNativeValues(e, 'Type', 1)
    else SetElementNativeValues(e, 'Type', mtype);     // 1 Sit, 2 Lay
    SetElementNativeValues(e, 'Entry Points', entry);  // chairs: Front
  end;
  lst := SizeList(rec, 'SNAM', 'SNAM', n);
  for i := 0 to n - 1 do begin
    e := ElementByIndex(lst, i);
    SetElementNativeValues(e, 'Offset X', StrToInt(seatX[i]) / 100);
    SetElementNativeValues(e, 'Offset Y', StrToInt(seatY[i]) / 100);
    if StrToInt(seatZ[i]) = -999999 then SetElementNativeValues(e, 'Offset Z', tz)
    else SetElementNativeValues(e, 'Offset Z', StrToInt(seatZ[i]) / 100);
    // FO4Edit shows and takes this angle in degrees (it stores radians): heading is radians x 10000
    SetElementNativeValues(e, 'Rotation Z', StrToInt(seatH[i]) / 10000 * 57.2957795131);
    if kwid <> 0 then SetElementNativeValues(e, 'Keyword', kwid);
    if Assigned(ElementByPath(e, 'Entry Types')) then SetElementNativeValues(e, 'Entry Types', etypes);
  end;
  seatX.Clear; seatY.Clear; seatZ.Clear; seatH.Clear;
  if isNew then s := ' (new)' else s := '';
  if mtype = 2 then what := ' sleeper(s), height ' + GetElementEditValues(ElementByIndex(ElementByPath(rec, 'SNAM'), 0), 'Offset Z') + ', turned '
  else what := ' seat(s), first seat turned ';
  Say('furniture ' + edid + ' "' + GetElementEditValues(rec, 'FULL') + '" ' + model + ', ' + IntToStr(n) +
      what + GetElementEditValues(ElementByIndex(ElementByPath(rec, 'SNAM'), 0), 'Rotation Z') +
      ' deg, keyword "' + GetElementEditValues(ElementByIndex(ElementByPath(rec, 'SNAM'), 0), 'Keyword') + '"' + s);
end;

// ---------------------------------------------------------------- object IDs for other mods' files
// FORGE-ID <signature> <EditorID> <object ID>: the FormID without its load-order digits, as
// Fusion Vehicles' catalog names a record (MyMod.esp|000801)
// a vehicle's missiles: the game's own missile launcher and its ammo, found by their EditorIDs (or the launcher
// by the ammo it takes), so the catalog can name them
procedure SayMissiles(edid: string; minSpeed: integer);
var
  ammo, wpn, g, r, t, proj: IInterface;
  i: integer;
  spd: double;
begin
  ammo := FindRec('AMMO', 'AmmoMissile');
  wpn := FindRec('WEAP', 'MissileLauncher');
  if Assigned(ammo) and not Assigned(wpn) then begin
    g := GroupBySignature(GameMaster, 'WEAP');
    for i := 0 to ElementCount(g) - 1 do begin
      r := ElementByIndex(g, i);
      if Signature(r) <> 'WEAP' then Continue;
      t := LinksTo(ElementByPath(r, 'DNAM\Ammo'));
      if Assigned(t) and (GetLoadOrderFormID(t) = GetLoadOrderFormID(ammo)) then begin
        wpn := r;
        Break;
      end;
    end;
  end;
  if not (Assigned(ammo) and Assigned(wpn)) then begin
    Problem('missiles: the missile launcher or its ammo (AmmoMissile) was not found in Fallout4.esm');
    Exit;
  end;
  logSL.Add('FORGE-ID VWEAP missile ' + GetFileName(GetFile(wpn)) + '|' + IntToHex(FormID(wpn) and $FFFFFF, 6));
  logSL.Add('FORGE-ID VAMMO missile ' + GetFileName(GetFile(ammo)) + '|' + IntToHex(FormID(ammo) and $FFFFFF, 6));
  Say('missiles: ' + EditorID(wpn) + ' firing ' + EditorID(ammo));
  // its own faster missile: the game's flies at about the speed of a helicopter at full tilt, so a turning
  // helicopter catches its own missile; this one leaves it well behind. A plane's is faster still
  // (minSpeed: about three times its top speed), or the plane flies into the missile it just fired
  proj := Own('PROJ', edid);
  if not Assigned(proj) then begin
    t := LinksTo(ElementByPath(ammo, 'DNAM\Projectile'));
    if not Assigned(t) then begin
      Problem('missiles: AmmoMissile has no projectile');
      Exit;
    end;
    proj := wbCopyElementToFile(t, plugin, True, True);
    if not Assigned(proj) then begin
      Problem('missiles: could not copy ' + EditorID(t));
      Exit;
    end;
    SetElementEditValues(proj, 'EDID', edid);
  end;
  spd := GetElementNativeValues(proj, 'DNAM\Speed');
  if minSpeed < 6000 then minSpeed := 6000;
  if spd < minSpeed then SetElementNativeValues(proj, 'DNAM\Speed', minSpeed);
  Say('missiles: ' + edid + ' flies at ' + GetElementEditValues(proj, 'DNAM\Speed') + ' (the game''s missile: ' + FloatToStr(spd) + ')');
  logSL.Add('FORGE-ID PROJ ' + edid + ' ' + IntToHex(FormID(proj) and $FFFFFF, 6));
end;

procedure SayID(sig, edid: string);
var
  rec: IInterface;
begin
  rec := Own(sig, edid);
  if not Assigned(rec) then begin
    Problem(sig + ' ' + edid + ' not found for its ID');
    Exit;
  end;
  logSL.Add('FORGE-ID ' + sig + ' ' + edid + ' ' + IntToHex(FormID(rec) and $FFFFFF, 6));
end;

// ---------------------------------------------------------------- workshop tab
function ParentList(want: cardinal): IInterface;
var
  flsts, f, ents: IInterface;
  j, k: integer;
begin
  Result := nil;
  flsts := GroupBySignature(GameMaster, 'FLST');
  for j := 0 to ElementCount(flsts) - 1 do begin
    f := ElementByIndex(flsts, j);
    ents := ElementByName(f, 'FormIDs');
    for k := 0 to ElementCount(ents) - 1 do
      if GetLoadOrderFormID(LinksTo(ElementByIndex(ents, k))) = want then begin
        Result := f;
        Exit;
      end;
  end;
end;

// the top-level build menu called menuName (e.g. Decorations): a list in the main workshop menu
procedure FindMenu(menuName: string);
var
  flsts, f, p: IInterface;
  j: integer;
begin
  menuList := nil;
  flsts := GroupBySignature(GameMaster, 'FLST');
  for j := 0 to ElementCount(flsts) - 1 do begin
    f := ElementByIndex(flsts, j);
    if not SameText(Trim(GetElementEditValues(f, 'FULL')), menuName) then Continue;
    p := ParentList(GetLoadOrderFormID(f));
    if Assigned(p) and not Assigned(ParentList(GetLoadOrderFormID(p))) then begin
      menuList := f;
      Say('menu ' + menuName + ' = ' + EditorID(f) + ' [' + LocalHex(f) + ']');
      Exit;
    end;
  end;
  Problem('no top-level workshop menu named "' + menuName + '"');
end;

// ---------------------------------------------------------------- menu picker
// every workshop menu list in the load order (vanilla, DLC, mods), for FO4RGE's menu picker:
// one line per list: L|file|id|EditorID|name, then a tab + sig|file|id|EditorID|name per entry
// that is a sub-list or a menu category (a Recipe Filter keyword)
function FindPlaced(sig, fileName, hex: string): IInterface;
var
  i, j: integer;
  f, g, r: IInterface;
begin
  Result := nil;
  for i := 0 to FileCount - 1 do begin
    f := FileByIndex(i);
    if not SameText(GetFileName(f), fileName) then Continue;
    g := GroupBySignature(f, sig);
    for j := 0 to ElementCount(g) - 1 do begin
      r := ElementByIndex(g, j);
      if IsMaster(r) and SameText(LocalHex(r), hex) then begin
        Result := r;
        Exit;
      end;
    end;
  end;
end;

// a menu entry RobCo Patcher adds while the game runs (from the Formlist inis, which FO4RGE's own
// builds write too): 'target file|hex>added file|hex', file names lower case
procedure RobcoAdd(s: string);
begin
  robcoSL.Add(s);
end;

function MenuEntry(t: IInterface): string;
begin
  Result := '';
  if not Assigned(t) then Exit;
  t := MasterOrSelf(t);
  if (Signature(t) = 'FLST') or ((Signature(t) = 'KYWD') and
     SameText(GetElementEditValues(t, 'TNAM'), 'Recipe Filter')) then
    Result := #9 + Signature(t) + '|' + GetFileName(GetFile(t)) + '|' + LocalHex(t) + '|' +
              EditorID(t) + '|' + GetElementEditValues(WinningOverride(t), 'FULL');
end;

procedure DumpMenus(path: string);
var
  sl: TStringList;
  i, j, k, p: integer;
  f, g, r, w, ents, t: IInterface;
  line, key, add, af: string;
  hits: TStringList;
begin
  hits := TStringList.Create;
  sl := TStringList.Create;
  try
    for i := 0 to FileCount - 1 do begin
      f := FileByIndex(i);
      g := GroupBySignature(f, 'FLST');
      for j := 0 to ElementCount(g) - 1 do begin
        r := ElementByIndex(g, j);
        if not IsMaster(r) then Continue;
        w := WinningOverride(r);
        ents := ElementByName(w, 'FormIDs');
        line := '';
        for k := 0 to ElementCount(ents) - 1 do
          line := line + MenuEntry(LinksTo(ElementByIndex(ents, k)));
        key := LowerCase(GetFileName(f)) + '|' + LocalHex(r) + '>';
        for k := 0 to robcoSL.Count - 1 do begin
          if Pos(key, robcoSL[k]) <> 1 then Continue;
          add := Copy(robcoSL[k], Length(key) + 1, 999);
          p := Pos('|', add);
          af := Copy(add, 1, p - 1);
          add := Copy(add, p + 1, 999);
          t := FindPlaced('KYWD', af, add);
          if not Assigned(t) then t := FindPlaced('FLST', af, add);
          line := line + MenuEntry(t);
          if Assigned(t) then hits.Add(robcoSL[k] + ' = ' + EditorID(t) + ' "' +
                                      GetElementEditValues(WinningOverride(t), 'FULL') + '"')
          else hits.Add(robcoSL[k] + ' = not found (is ' + af + ' loaded?)');
        end;
        if line <> '' then
          sl.Add('L|' + GetFileName(f) + '|' + LocalHex(r) + '|' + EditorID(r) + '|' +
                 GetElementEditValues(w, 'FULL') + line);
      end;
    end;
    sl.SaveToFile(path);
    Say('RobCo Patcher menu additions: ' + IntToStr(robcoSL.Count) + ' in the inis, ' +
        IntToStr(hits.Count) + ' matched to a menu list in the loaded plugins');
    for k := 0 to hits.Count - 1 do Say('  robco ' + hits[k]);
    hits.Free;
    Say('menus: ' + IntToStr(sl.Count) + ' workshop menu lists in your load order, saved for the menu picker');
  finally
    sl.Free;
  end;
end;

// where the objects go, from the menu picker: 'list' = FO4RGE's own tab inside that menu list,
// 'category' = straight into an existing category (no tab of our own); empty = top-level menu
procedure SetPlace(kind, fileName, hex, lbl: string);
begin
  placeKind := kind; placeFile := fileName; placeHex := hex; placeLabel := lbl;
end;

// a duplicate tab keyword: it and the tab icons tagged with it go
procedure DropTab(t: IInterface);
var
  g, a, kws: IInterface;
  i, j: integer;
begin
  g := GroupBySignature(plugin, 'ARTO');
  for i := ElementCount(g) - 1 downto 0 do begin
    a := ElementByIndex(g, i);
    kws := ElementByPath(a, 'KWDA');
    for j := 0 to ElementCount(kws) - 1 do
      if Assigned(LinksTo(ElementByIndex(kws, j))) and (FormID(LinksTo(ElementByIndex(kws, j))) = FormID(t)) then begin
        Say('removed tab icon ' + EditorID(a) + ' (of the duplicate tab)');
        Remove(a);
        Break;
      end;
  end;
  Say('removed tab ' + EditorID(t) + ': a second tab of the same name');
  Remove(t);
end;

// an icon (an Art Object tagged with the tab) already shows the tab
function TabHasIcon(t: IInterface): boolean;
var
  g, a, kws: IInterface;
  i, j: integer;
begin
  Result := False;
  g := GroupBySignature(plugin, 'ARTO');
  for i := 0 to ElementCount(g) - 1 do begin
    a := ElementByIndex(g, i);
    kws := ElementByPath(a, 'KWDA');
    for j := 0 to ElementCount(kws) - 1 do
      if Assigned(LinksTo(ElementByIndex(kws, j))) and (FormID(LinksTo(ElementByIndex(kws, j))) = FormID(t)) then begin
        Result := True;
        Exit;
      end;
  end;
end;

// a tab of this name already in the plugin (another project added to it made it): Nil if none
function TabNamed(nm: string; notThis: IInterface): IInterface;
var
  g, r: IInterface;
  i: integer;
begin
  Result := nil;
  g := GroupBySignature(plugin, 'KYWD');
  for i := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, i);
    if Assigned(notThis) and (FormID(r) = FormID(notThis)) then Continue;
    if SameText(GetElementEditValues(r, 'TNAM'), 'Recipe Filter') and
       SameText(Trim(GetElementEditValues(r, 'FULL')), Trim(nm)) then begin
      Result := r;
      Exit;
    end;
  end;
end;

procedure MakeTab(edid, nm, menuName: string);
var
  c: IInterface;
begin
  tabShared := False;
  tabIconSkip := False;
  if placeKind = 'category' then begin
    c := FindPlaced('KYWD', placeFile, placeHex);
    if not Assigned(c) then begin
      Problem('menu category ' + placeLabel + ' (' + placeFile + ' ' + placeHex + ') not found: is ' +
              placeFile + ' in your load order? Pick the menu again');
      Exit;
    end;
    AddMaster(GetFileName(GetFile(c)));   // a mod's category makes that mod a master
    kw := c;
    menuList := nil;
    Say('menu: straight into ' + placeLabel + ' = ' + EditorID(c) + ' [' + placeFile + ' ' + placeHex + '], no tab of its own');
    Exit;
  end;
  kw := Own('KYWD', edid);
  c := TabNamed(nm, kw);
  if Assigned(c) then begin                 // the same tab as the plugin's other objects: one tab, not two
    if Assigned(kw) then DropTab(kw);       // this project's own copy of it, from an earlier build
    kw := c;
    tabIconSkip := TabHasIcon(kw);
    Say('tab "' + nm + '" is already in this plugin (' + EditorID(kw) + ' id ' + LocalHex(kw) +
        '): these objects go in it too');
    if not tabOwner then begin              // added to the plugin: the plugin's own project puts it in the menu
      tabShared := True;
      Exit;
    end;
  end;
  if not Assigned(kw) then kw := NewRec('KYWD', edid);
  if not Assigned(ElementByPath(kw, 'FULL')) then Add(kw, 'FULL', True);
  SetElementEditValues(kw, 'FULL', nm);
  if not Assigned(ElementByPath(kw, 'TNAM')) then Add(kw, 'TNAM', True);
  SetElementEditValues(kw, 'TNAM', 'Recipe Filter');
  Say('tab ' + edid + ' "' + nm + '" id ' + LocalHex(kw));
  if placeKind = 'list' then begin
    menuList := FindPlaced('FLST', placeFile, placeHex);
    if Assigned(menuList) then
      Say('menu ' + placeLabel + ' = ' + EditorID(menuList) + ' [' + placeFile + ' ' + placeHex + ']')
    else
      Problem('menu ' + placeLabel + ' (' + placeFile + ' ' + placeHex + ') not found: is ' +
              placeFile + ' in your load order? Pick the menu again');
  end else if placeKind = 'wrap' then begin
    menuList := wrapList;
    Say('menu ' + placeLabel + ' = ' + EditorID(menuList) + ' (the category turned into a menu)');
  end else
    FindMenu(menuName);
end;

function IsRecipeFilterArt(r: IInterface): boolean;
var
  kws, k: IInterface;
  i: integer;
begin
  Result := False;
  kws := ElementByPath(r, 'KWDA');
  for i := 0 to ElementCount(kws) - 1 do begin
    k := LinksTo(ElementByIndex(kws, i));
    if Assigned(k) and (Signature(k) = 'KYWD') and
       SameText(GetElementEditValues(k, 'TNAM'), 'Recipe Filter') then begin
      Result := True;
      Exit;
    end;
  end;
end;

// an Art Object showing `mesh`; tagged with the tab keyword when forTab, else wearing `swap`
function MakeArt(edid, mesh, swap: string; forTab: boolean): IInterface;
var
  g, r, tmpl, kws, sw: IInterface;
  j: integer;
begin
  Result := Own('ARTO', edid);
  if not Assigned(Result) then begin
    tmpl := nil;
    g := GroupBySignature(GameMaster, 'ARTO');
    for j := 0 to ElementCount(g) - 1 do begin
      r := ElementByIndex(g, j);
      if IsRecipeFilterArt(r) then begin
        tmpl := r;
        Break;
      end;
    end;
    if not Assigned(tmpl) then begin
      Problem('no vanilla workshop icon to copy for ' + edid);
      Exit;
    end;
    Result := wbCopyElementToFile(tmpl, plugin, True, True);
    SetElementEditValues(Result, 'EDID', edid);
  end;
  RemoveElement(Result, 'Model');
  Add(Result, 'Model', True);
  SetElementEditValues(Result, 'Model\MODL', mesh);
  RemoveElement(Result, 'KWDA');
  RemoveElement(Result, 'KSIZ');
  if forTab then begin
    kws := Add(Result, 'KWDA', True);
    if ElementCount(kws) = 0 then ElementAssign(kws, HighInteger, nil, False);
    SetEditValue(ElementByIndex(kws, 0), RefHex(kw));
  end;
  if swap <> '' then begin
    sw := Own('MSWP', swap);
    if Assigned(sw) then begin
      Add(ElementByPath(Result, 'Model'), 'MODS', True);
      SetElementEditValues(Result, 'Model\MODS', RefHex(sw));
    end else
      Problem('icon ' + edid + ': material swap ' + swap + ' not found');
  end;
end;

// the icon mesh of a menu entry: the Art Object tagged with its keyword, in any loaded file ('' if none)
function IconMeshOf(k: IInterface): string;
var
  i, j, m: integer;
  g, a, kws, t: IInterface;
begin
  Result := '';
  for i := 0 to FileCount - 1 do begin
    g := GroupBySignature(FileByIndex(i), 'ARTO');
    for j := 0 to ElementCount(g) - 1 do begin
      a := ElementByIndex(g, j);
      kws := ElementByPath(a, 'KWDA');
      for m := 0 to ElementCount(kws) - 1 do begin
        t := LinksTo(ElementByIndex(kws, m));
        if Assigned(t) and (GetLoadOrderFormID(t) = GetLoadOrderFormID(k)) then begin
          Result := GetElementEditValues(a, 'Model\MODL');
          if Result <> '' then Exit;
        end;
      end;
    end;
  end;
end;

// a New submenu in a category (which holds objects, not submenus): the category becomes a menu of the same
// name and icon, holding the original category (all that's in it stays there) and then the submenus put in
// it. RobCo Patcher swaps the category for the new menu in the menu it was in (WriteIni), so no vanilla or
// other mod's record is edited. Every project putting a submenu in the same category shares the menu (edid)
procedure WrapCategory(parentFile, parentHex, edid: string);
var
  c, p, hdr, lst, ents, e, t, keepKw: IInterface;
  keep: TStringList;
  i: integer;
  nm, mesh: string;
begin
  c := FindPlaced('KYWD', placeFile, placeHex);
  p := FindPlaced('FLST', parentFile, parentHex);
  if not (Assigned(c) and Assigned(p)) then begin
    Problem('menu category ' + placeLabel + ' (' + placeFile + ' ' + placeHex + ') or the menu it is in (' +
            parentFile + ' ' + parentHex + ') not found: is ' + placeFile + ' in your load order? Pick it again');
    Exit;
  end;
  AddMaster(GetFileName(GetFile(c)));
  AddMaster(GetFileName(GetFile(p)));
  nm := Trim(GetElementEditValues(c, 'FULL'));
  if nm = '' then nm := EditorID(c);
  hdr := Own('KYWD', edid + '_Filter');
  if not Assigned(hdr) then hdr := NewRec('KYWD', edid + '_Filter');
  if not Assigned(ElementByPath(hdr, 'FULL')) then Add(hdr, 'FULL', True);
  SetElementEditValues(hdr, 'FULL', nm);
  if not Assigned(ElementByPath(hdr, 'TNAM')) then Add(hdr, 'TNAM', True);
  SetElementEditValues(hdr, 'TNAM', 'Recipe Filter');
  lst := Own('FLST', edid);
  if not Assigned(lst) then lst := NewRec('FLST', edid);
  if not Assigned(ElementByPath(lst, 'FULL')) then Add(lst, 'FULL', True);
  SetElementEditValues(lst, 'FULL', nm);
  // its header keyword first (name and icon), the original category, then what's in it already
  keep := TStringList.Create;
  try
    ents := ElementByPath(lst, 'FormIDs');
    for i := 0 to ElementCount(ents) - 1 do begin
      t := LinksTo(ElementByIndex(ents, i));
      if Assigned(t) and (GetLoadOrderFormID(t) <> GetLoadOrderFormID(hdr)) and
         (GetLoadOrderFormID(t) <> GetLoadOrderFormID(c)) then keep.Add(RefHex(t));
    end;
    RemoveElement(lst, 'FormIDs');
    ents := Add(lst, 'FormIDs', True);
    if ElementCount(ents) = 0 then ElementAssign(ents, HighInteger, nil, False);
    SetEditValue(ElementByIndex(ents, 0), RefHex(hdr));
    e := ElementAssign(ents, HighInteger, nil, False);
    SetEditValue(e, RefHex(c));
    for i := 0 to keep.Count - 1 do begin
      e := ElementAssign(ents, HighInteger, nil, False);
      SetEditValue(e, keep[i]);
    end;
  finally
    keep.Free;
  end;
  mesh := IconMeshOf(c);
  if mesh <> '' then begin                      // the category's own icon, on the new menu
    keepKw := kw;
    kw := hdr;
    MakeArt(edid + '_Icon', mesh, '', True);
    kw := keepKw;
  end;
  wrapList := lst; wrapParent := p; wrapCat := c;
  placeKind := 'wrap';
  Say('category ' + placeLabel + ' (' + EditorID(c) + ') becomes the menu ' + edid + ' "' + nm + '" id ' +
      LocalHex(lst) + ' in ' + EditorID(p) + ', holding the original category and your submenu; icon ' + mesh);
  // so this build's saved menu list shows it at once (RobCo Patcher swaps it in, in game)
  robcoSL.Add(LowerCase(GetFileName(GetFile(p))) + '|' + LocalHex(p) + '>' +
              LowerCase(GetFileName(plugin)) + '|' + LocalHex(lst));
end;

// a new submenu in the chosen menu, with this project's tab inside it: a form list whose first
// entry is the submenu's own keyword (its name and icon, as vanilla submenus), then the tabs in it.
// RobCo Patcher adds the list to the menu (WriteIni). Projects in the same plugin naming the same
// submenu share it: each adds its tab to the list.
procedure MakeSubmenu(flstEdid, hdrEdid, nm, iconEdid, iconMesh: string);
var
  hdr, lst, ents, e, t, tabKw: IInterface;
  keep: TStringList;
  i: integer;
begin
  subList := nil;
  if placeKind = 'category' then begin
    Problem('New submenu "' + nm + '": it goes in a menu, but Submenu is set to an existing category. ' +
            'Pick a menu (or clear Submenu) to make a new one');
    Exit;
  end;
  if not (Assigned(kw) and Assigned(menuList)) then Exit;
  tabKw := kw;
  hdr := Own('KYWD', hdrEdid);
  if not Assigned(hdr) then hdr := NewRec('KYWD', hdrEdid);
  if not Assigned(ElementByPath(hdr, 'FULL')) then Add(hdr, 'FULL', True);
  SetElementEditValues(hdr, 'FULL', nm);
  if not Assigned(ElementByPath(hdr, 'TNAM')) then Add(hdr, 'TNAM', True);
  SetElementEditValues(hdr, 'TNAM', 'Recipe Filter');
  lst := Own('FLST', flstEdid);
  if not Assigned(lst) then lst := NewRec('FLST', flstEdid);
  if not Assigned(ElementByPath(lst, 'FULL')) then Add(lst, 'FULL', True);
  SetElementEditValues(lst, 'FULL', nm);
  // what's in it already (other projects' tabs), then: the submenu's keyword first, those, this tab
  keep := TStringList.Create;
  try
    ents := ElementByPath(lst, 'FormIDs');
    for i := 0 to ElementCount(ents) - 1 do begin
      t := LinksTo(ElementByIndex(ents, i));
      if Assigned(t) and (GetLoadOrderFormID(t) <> GetLoadOrderFormID(hdr)) and
         (GetLoadOrderFormID(t) <> GetLoadOrderFormID(tabKw)) then keep.Add(RefHex(t));
    end;
    keep.Add(RefHex(tabKw));
    RemoveElement(lst, 'FormIDs');
    ents := Add(lst, 'FormIDs', True);
    if ElementCount(ents) = 0 then ElementAssign(ents, HighInteger, nil, False);
    SetEditValue(ElementByIndex(ents, 0), RefHex(hdr));
    for i := 0 to keep.Count - 1 do begin
      e := ElementAssign(ents, HighInteger, nil, False);
      SetEditValue(e, keep[i]);
    end;
    Say('new submenu ' + flstEdid + ' "' + nm + '" id ' + LocalHex(lst) + ' in ' + EditorID(menuList) +
        ', holding ' + IntToStr(keep.Count) + ' tab(s): this one is ' + EditorID(tabKw));
  finally
    keep.Free;
  end;
  if iconMesh <> '' then begin                  // its icon: as a tab's, on the submenu's keyword
    kw := hdr;
    if Assigned(MakeArt(iconEdid, iconMesh, '', True)) then Say('submenu icon ' + iconEdid + ' -> ' + iconMesh);
    kw := tabKw;
  end;
  subList := lst;
  // so this build's saved menu list shows it in the menu at once (RobCo Patcher adds it in game)
  robcoSL.Add(LowerCase(GetFileName(GetFile(menuList))) + '|' + LocalHex(menuList) + '>' +
              LowerCase(GetFileName(plugin)) + '|' + LocalHex(lst));
end;

procedure MakeTabIcon(edid, mesh: string);
begin
  if placeKind = 'category' then Exit;          // an existing category keeps its own icon
  if tabShared or tabIconSkip then Exit;        // a shared tab keeps the icon it has
  if Assigned(MakeArt(edid, mesh, '', True)) then Say('tab icon ' + edid + ' -> ' + mesh);
end;

// ---------------------------------------------------------------- recipes
procedure CompAdd(edid: string; n: integer);
begin
  compNames.Add(edid);
  compCounts.Add(IntToStr(n));
end;

function FindTemplate: IInterface;
var
  g, r: IInterface;
  j: integer;
begin
  Result := nil;
  g := GroupBySignature(GameMaster, 'COBJ');
  for j := 0 to ElementCount(g) - 1 do begin
    r := ElementByIndex(g, j);
    if (Pos('workshop_co_', LowerCase(EditorID(r))) = 1) and Assigned(ElementByPath(r, 'FNAM')) then begin
      Result := r;
      Exit;
    end;
  end;
end;

procedure PerkAdd(edid: string);
begin
  perkList.Add(edid);
end;

procedure MakeRecipe(edid, sig, statEdid, iconEdid, iconMesh, swap, desc: string);
var
  rec, stat, comps, c, cmp, cats, art, conds, pk: IInterface;
  i, made: integer;
begin
  stat := OwnAny(sig, statEdid);
  if not Assigned(stat) then begin
    Problem(edid + ': ' + sig + ' ' + statEdid + ' not found');
    Exit;
  end;
  rec := Own('COBJ', edid);
  if not Assigned(rec) then begin
    rec := wbCopyElementToFile(FindTemplate, plugin, True, True);
    SetElementEditValues(rec, 'EDID', edid);
  end;
  SetElementEditValues(rec, 'CNAM', RefHex(stat));
  RemoveElement(rec, 'Conditions');
  // perks the player needs to build it: one HasPerk == 1 condition each (all are needed)
  if perkList.Count > 0 then begin
    conds := Add(rec, 'Conditions', True);
    made := 0;
    for i := 0 to perkList.Count - 1 do begin
      pk := FindRec('PERK', perkList[i]);
      if not Assigned(pk) then begin
        Problem(edid + ': perk ' + perkList[i] + ' not found (use its EditorID, e.g. LocalLeader01)');
        Continue;
      end;
      AddMaster(GetFileName(GetFile(pk)));
      if (made = 0) and (ElementCount(conds) > 0) then c := ElementByIndex(conds, 0)
      else c := ElementAssign(conds, HighInteger, nil, False);
      made := made + 1;
      SetElementNativeValues(c, 'CTDA\Type', 0);                 // Equal to
      SetElementEditValues(c, 'CTDA\Function', 'HasPerk');
      SetElementEditValues(c, 'CTDA\Parameter #1', RefHex(pk));
      SetElementNativeValues(c, 'CTDA\Comparison Value', 1);
      SetElementEditValues(c, 'CTDA\Run On', 'Subject');
      Say(edid + ' needs perk ' + EditorID(pk) + ' (' + GetElementEditValues(pk, 'FULL') + ')');
    end;
    if made = 0 then RemoveElement(rec, 'Conditions');
    perkList.Clear;
  end;
  // the text shown at the top of the workshop menu: the copied vanilla recipe's text otherwise
  RemoveElement(rec, 'DESC');
  if desc <> '' then begin
    Add(rec, 'DESC', True);
    SetElementEditValues(rec, 'DESC', desc);
  end;
  RemoveElement(rec, 'FVPA');
  comps := Add(rec, 'FVPA', True);
  for i := 0 to compNames.Count - 1 do begin
    if (i = 0) and (ElementCount(comps) > 0) then c := ElementByIndex(comps, 0)
    else c := ElementAssign(comps, HighInteger, nil, False);
    cmp := FindRec('CMPO', compNames[i]);
    if not Assigned(cmp) then begin
      Problem(edid + ': component ' + compNames[i] + ' not found');
      Continue;
    end;
    SetElementEditValues(c, 'Component', RefHex(cmp));
    SetElementEditValues(c, 'Count', compCounts[i]);
  end;
  RemoveElement(rec, 'FNAM');
  cats := Add(rec, 'FNAM', True);
  if ElementCount(cats) = 0 then ElementAssign(cats, HighInteger, nil, False);
  SetEditValue(ElementByIndex(cats, 0), RefHex(kw));
  if iconEdid <> '' then begin
    art := MakeArt(iconEdid, iconMesh, swap, False);
    if Assigned(art) then begin
      if not Assigned(ElementByPath(rec, 'ANAM')) then Add(rec, 'ANAM', True);
      SetElementEditValues(rec, 'ANAM', RefHex(art));
    end;
  end;
  Say('recipe ' + edid + ' -> ' + statEdid + ', ' + IntToStr(ElementCount(ElementByPath(rec, 'FVPA'))) +
      ' components, icon "' + GetElementEditValues(rec, 'ANAM') + '"');
end;

// ---------------------------------------------------------------- finish
procedure WriteIni(dir, fileName: string);
var
  sl: TStringList;
  i: integer;
begin
  if tabShared then begin                    // the tab's own project's ini puts it in the menu already
    sl := TStringList.Create;
    try
      sl.Add('; the tab ' + EditorID(kw) + ' is shared: the ini of the project that made it puts it in the menu');
      ForceDirectories(dir);
      sl.SaveToFile(dir + fileName);
    finally
      sl.Free;
    end;
    Exit;
  end;
  if not (Assigned(menuList) and Assigned(kw)) then Exit;
  sl := TStringList.Create;
  try
    if Assigned(wrapList) then begin            // a category turned into a menu: swap it for the menu
      sl.Add('filterByFormLists=' + GetFileName(GetFile(wrapParent)) + '|' + LocalHex(wrapParent) +
             ':formsToRemove=' + GetFileName(GetFile(wrapCat)) + '|' + LocalHex(wrapCat));
      sl.Add('filterByFormLists=' + GetFileName(GetFile(wrapParent)) + '|' + LocalHex(wrapParent) +
             ':formsToAdd=' + GetFileName(plugin) + '|' + LocalHex(wrapList));
    end;
    if Assigned(subList) then                   // a new submenu: the list goes in the menu, the tab is in it
      sl.Add('filterByFormLists=' + GetFileName(GetFile(menuList)) + '|' + LocalHex(menuList) +
             ':formsToAdd=' + GetFileName(plugin) + '|' + LocalHex(subList))
    else
    sl.Add('filterByFormLists=' + GetFileName(GetFile(menuList)) + '|' + LocalHex(menuList) +
           ':formsToAdd=' + GetFileName(plugin) + '|' + LocalHex(kw));
    ForceDirectories(dir);
    sl.SaveToFile(dir + fileName);
    for i := 0 to sl.Count - 1 do Say('ini ' + sl[i]);
  finally
    sl.Free;
  end;
end;

procedure CheckESL;
var
  g, r: IInterface;
  i, j: integer;
begin
  if not GetIsESL(plugin) then Exit;
  for i := 0 to ElementCount(plugin) - 1 do begin
    g := ElementByIndex(plugin, i);
    if Signature(g) = 'TES4' then Continue;
    for j := 0 to ElementCount(g) - 1 do begin
      r := ElementByIndex(g, j);
      if (FormID(r) and $00FFFFFF) > $FFF then
        Problem(EditorID(r) + ' has FormID ' + IntToHex(FormID(r), 8) +
                ', too high for an ESL: compact FormIDs for ESL in FO4Edit, then run again');
    end;
  end;
end;

// a plugin listed among its own masters (built by an older FO4RGE): CleanMasters drops it, as nothing can use it
procedure DropSelfMaster;
var
  i: integer;
begin
  for i := 0 to MasterCount(plugin) - 1 do
    if SameText(GetFileName(MasterByIndex(plugin, i)), GetFileName(plugin)) then begin
      CleanMasters(plugin);
      Say('removed ' + GetFileName(plugin) + ' from its own masters (a cycle: mod managers warn about it)');
      Exit;
    end;
end;

procedure ForgeEnd;
begin
  if Assigned(plugin) then begin
    DropSelfMaster;
    CheckESL;
  end;
  if problems = 0 then logSL.Add('FORGE-PASS') else logSL.Add('FORGE-FAIL ' + IntToStr(problems));
  logSL.SaveToFile(resultPath);
end;
