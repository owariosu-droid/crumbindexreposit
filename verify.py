import asyncio, tempfile, os
from unittest.mock import Mock, AsyncMock
from types import SimpleNamespace as NS
import discord
tmp=tempfile.TemporaryDirectory()
os.environ.update(DATABASE_PATH=tmp.name+'/test.db',DISCORD_TOKEN='test',GUILD_ID='1')
import database, memory
async def verify():
    await database.init_database()
    async with database.aiosqlite.connect(database.DATABASE_PATH) as db:
        for n,(g,u,c,t) in enumerate([(1,2,3,'My schedule Monday 9-5'),(1,2,4,'Tue 10am to 3pm'),(1,2,3,'My shift Wed 7-11'),(1,2,5,'Thu 8-6'),(1,8,4,'Mon 1-2'),(2,2,3,'Tue 1-3'),(1,2,3,'my printer guide')],1):
            await db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?,?,?)',(n,g,c,'test',u,'user',t,f'2025-01-0{n}T12:00:00+00:00','url'))
        await db.commit()
    channels=[NS(id=x,name='general',permissions_for=lambda u,x=x:NS(view_channel=x!=5,read_message_history=True)) for x in [3,4,5]]
    i=NS(guild_id=1,user=NS(id=2),guild=NS(text_channels=channels,me=object()))
    search=AsyncMock(return_value=[{}])
    async def ask(q):
        state,rows,title=await memory.resolve(i,q,False,2,search)
        if rows: await memory.context((1,2),state)
        return [r.get('snippet','') for r in rows]
    await ask('printer setup guide')
    assert await ask('What was my previous schedule?')==['Tue 10am to 3pm']
    assert await ask('before that?')==['My schedule Monday 9-5']
    assert len(await ask('show all'))==2
    assert await ask('more')==['My schedule Monday 9-5']
    await ask('back to printer')
    assert search.call_args.kwargs['query']=='printer setup guide'
    assert await ask('my printer guide')==['my printer guide']
    assert not await memory.context((2,2)) and not await memory.context((1,3))
    await memory.context((1,2),{})
    assert not await ask('before that')
    print('OK')
asyncio.run(verify())
