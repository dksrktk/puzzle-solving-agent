"""Restore a numeric episode from private logs, without exposing research scores."""
import hashlib
import json
from pathlib import Path

from harness import INSTRUCTIONS, PROGRESS_INSTRUCTION, TOOLS


def restore_run(directory, env, model, reasoning, encoding, input_mode='numeric'):
    directory = Path(directory)
    data = (directory / 'events.jsonl').read_bytes()
    rows = [json.loads(line) for line in data.decode('utf-8').splitlines()]
    start, end = rows[0], rows[-1]
    config = start['config']
    if config.get('incremental',False)!=env.incremental:
        raise ValueError('Resume must preserve incremental mode')
    summary = json.loads((directory / 'summary.json').read_text(encoding='utf-8'))
    public = json.loads((directory / 'puzzle.json').read_text(encoding='utf-8'))
    if json.loads(json.dumps(env.puzzle.public())) != public:
        raise ValueError('Resume puzzle does not match')
    if (config['model'], config['reasoning'], config['encoding'], config['note_budget']) != (model, reasoning, encoding, env.note_budget):
        raise ValueError('Resume must preserve model, reasoning, encoding and note budget')
    if config.get('input_mode', 'numeric') != input_mode or input_mode not in ('numeric','selective'):
        raise ValueError('Resume requires matching numeric or selective input mode')
    if end['kind'] != 'end' or summary['solved']:
        raise ValueError('Expected a finished, unsolved run log')
    if config.get('resumed_from'):
        parent = restore_run(config['resumed_from'], env, model, reasoning, encoding,input_mode=input_mode)
        history = parent['history']
        resumed = next(r for r in rows if r['kind'] == 'resume')
        # Older logs did not record the extension message separately.
        message = resumed.get('user_message', {'budget_extension': config,
            'output_tokens_already_used': parent['summary']['output_tokens'],
            'instruction': 'Continue the same puzzle from the saved state. The resource limits have been increased.'})
        history.append({'role': 'user', 'content': json.dumps(message, ensure_ascii=False, separators=(',', ':'))})
        if env.state != start['state']:
            raise ValueError('Resume parent state does not match')
    else:
        env.write_notes(start['initial_notes'])
        history = [{'role': 'user', 'content': json.dumps({
            'puzzle': public, 'initial_state': 'all edges unknown',
            'notes': start['initial_notes'], 'budgets': config}, ensure_ascii=False, separators=(',', ':'))}]
        if input_mode=='selective':
            from image_board import image_part
            history=[{'role':'user','content':[{'type':'input_text','text':json.dumps({
                'initial_state':'all edges unknown','notes':start['initial_notes'],'budgets':config},
                ensure_ascii=False,separators=(',',':'))},image_part(directory/'board-initial.png')]}]
    pending = []
    discarded = []
    pending_image=None
    for row in rows[1:]:
        if row['kind']=='image' and input_mode=='selective':
            from image_board import image_part
            image_path=directory/row['path']
            if hashlib.sha256(image_path.read_bytes()).hexdigest()!=row['sha256']:
                raise ValueError('Saved overview image hash does not match')
            if row['path']!='board-initial.png':
                pending_image=image_path
        elif row['kind'] == 'response':
            if pending:
                raise ValueError('Saved response has unanswered tool calls')
            output = row['output']
            if row['status'] != 'completed' and not (
                    (row.get('incomplete_details') or {}).get('reason') == 'max_output_tokens'
                    and output and all(x.get('type') == 'reasoning' or (
                        x.get('type') == 'function_call' and x.get('status') == 'incomplete') for x in output)):
                raise ValueError('Cannot safely resume partial tool calls or messages')
            partial = [x for x in output if x.get('type') == 'function_call' and x.get('status') == 'incomplete']
            discarded.extend({'name':x['name'], 'call':row['call']} for x in partial)
            output = [x for x in output if x not in partial]
            for item in output:
                if item.get('type') == 'reasoning' and not item.get('encrypted_content'):
                    raise ValueError('Original encrypted reasoning is missing; sanitized exports cannot resume')
            history.extend(output)
            pending.extend(x for x in output if x.get('type') == 'function_call')
        elif row['kind'] == 'tool':
            if not pending:
                raise ValueError('Saved tool result has no call')
            tool = pending.pop(0)
            if tool['name'] != row['name']:
                raise ValueError('Saved tool ordering does not match')
            actual = env.execute(row['name'], row['arguments'])
            if input_mode=='selective' and row['name']=='restore':
                actual.pop('state',None)
            if actual != row['result'] or env.state != row['state'] or env.notes != row['notes']:
                raise ValueError('Replayed tool result or state does not match the log')
            tool_output=json.dumps(row['result'], ensure_ascii=False, separators=(',', ':'))
            if pending_image:
                tool_output=[{'type':'input_text','text':tool_output},image_part(pending_image)]
                pending_image=None
            history.append({'type': 'function_call_output', 'call_id': tool['call_id'],'output':tool_output})
    if pending or env.state != end['state']:
        raise ValueError('Saved final state is inconsistent')
    if discarded:
        history.append({'role':'user','content':'The last tool call was truncated by the response token limit and was not executed. The board and notes remain as in the last successful tool result.'})
    instructions = start.get('instructions', INSTRUCTIONS + (
        '\n' + PROGRESS_INSTRUCTION if config.get('progress_updates') else ''))
    return {'history': history, 'instructions': instructions, 'tools': start.get('tools', TOOLS),
            'config': config, 'summary': summary, 'events_sha256': hashlib.sha256(data).hexdigest(),
            'discarded_partial_calls':discarded}
