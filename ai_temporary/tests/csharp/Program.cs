using System ;
using System.Collections.Generic ;
using System.IO ;
using System.Text ;
using System.Text.Json.Nodes ;

namespace DungeonFloorMaster.Tests
{
	/// <summary>
	/// バイナリ形式を、documents/09-Deploy.md だけをもとに読み取り、JSON にして書き出す。Python の実装との照合に使う。
	/// </summary>
	public static class Program
	{
		private const ushort Inherit = 0xFFFF ;

		private static readonly string[] m_kinds = { "wall", "floor", "ceiling", "pillar", "prop" } ;
		private static readonly string[] m_places = { "floor", "ceiling", "north", "east", "south", "west", "pillarNE", "pillarSE", "pillarNW", "pillarSW" } ;

		// グリッドの項目と、64 ビットの中での位置と幅
		private static readonly ( string Name, int Shift, int Size )[] m_bits =
		{
			( "floor", 0, 4 ), ( "floorTurn", 4, 2 ), ( "ceiling", 6, 4 ), ( "ceilingTurn", 10, 2 ),
			( "north", 12, 4 ), ( "east", 16, 4 ), ( "south", 20, 4 ), ( "west", 24, 4 ),
			( "pillarNE", 28, 4 ), ( "pillarSE", 32, 4 ), ( "pillarNW", 36, 4 ), ( "pillarSW", 40, 4 ),
			( "cells", 44, 1 ), ( "zone", 53, 4 )
		} ;

		public static int Main( string[] args )
		{
			for( int i = 0 ; i + 1 < args.Length ; i += 2 )
			{
				File.WriteAllText( args[ i + 1 ], Read( File.ReadAllBytes( args[ i ] ) ).ToJsonString() ) ;
			}
			return 0 ;
		}

		private static uint Crc32( ReadOnlySpan<byte> data )
		{
			uint crc = 0xFFFFFFFF ;
			foreach( byte value in data )
			{
				crc ^= value ;
				for( int i = 0 ; i < 8 ; i ++ )
				{
					crc = ( crc & 1 ) != 0 ? ( crc >> 1 ) ^ 0xEDB88320 : crc >> 1 ;
				}
			}
			return ~crc ;
		}

		private static JsonObject Read( byte[] data )
		{
			if( Crc32( data.AsSpan( 0, data.Length - 4 ) ) != BitConverter.ToUInt32( data, data.Length - 4 ) )
			{
				throw new InvalidDataException( "CRC が一致しません" ) ;
			}

			using var reader = new BinaryReader( new MemoryStream( data ), Encoding.UTF8 ) ;
			if( Encoding.ASCII.GetString( reader.ReadBytes( 4 ) ) != "DFLB" || reader.ReadUInt16() != 5 )
			{
				throw new InvalidDataException( "対応していない形式です" ) ;
			}

			int loop = reader.ReadUInt16() ;
			int width = reader.ReadUInt16() ;
			int height = reader.ReadUInt16() ;
			int id = reader.ReadUInt16() ;
			int upperWall = reader.ReadByte() ;
			int outsideCount = reader.ReadByte() ;
			uint propCount = reader.ReadUInt32() ;
			uint attributeCount = reader.ReadUInt32() ;
			uint animationCount = reader.ReadUInt32() ;

			var texts = new string[ reader.ReadUInt16() ] ;
			for( int i = 0 ; i < texts.Length ; i ++ )
			{
				texts[ i ] = Encoding.UTF8.GetString( reader.ReadBytes( reader.ReadUInt16() ) ) ;
			}

			var output = new JsonObject
			{
				[ "id" ] = texts[ id ],
				[ "size" ] = new JsonArray( width, height ),
				[ "loop" ] = new JsonObject { [ "x" ] = ( loop & 1 ) != 0, [ "y" ] = ( loop & 2 ) != 0 },
				[ "upperWall" ] = upperWall,
				[ "slots" ] = ReadSlots( reader, texts )
			} ;

			if( outsideCount > 0 )
			{
				uint seed = reader.ReadUInt32() ;
				var weights = new JsonObject() ;
				for( int i = 0 ; i < outsideCount ; i ++ )
				{
					string number = reader.ReadByte().ToString() ;
					weights[ number ] = reader.ReadUInt16() ;
				}
				output[ "outside" ] = new JsonObject { [ "weights" ] = weights, [ "seed" ] = seed } ;
			}

			// 場所ごとの指定は、Y、X、場所の順に並べる
			var faces = new SortedDictionary<int, JsonObject>() ;
			ReadCells( reader, width, height, output, faces ) ;
			output[ "props" ] = ReadProps( reader, propCount, texts ) ;

			for( uint i = 0 ; i < attributeCount ; i ++ )
			{
				JsonObject face = Face( faces, reader.ReadByte(), reader.ReadByte(), reader.ReadByte() ) ;
				int type = reader.ReadByte() ;
				string name = texts[ reader.ReadUInt16() ] ;
				double value = reader.ReadDouble() ;
				if( face[ "attributes" ] is not JsonObject attributes )
				{
					face[ "attributes" ] = attributes = new JsonObject() ;
				}
				attributes[ name ] = type switch
				{
					0 => value != 0,
					1 => value,
					_ => texts[ ( int )value ]
				} ;
			}

			for( uint i = 0 ; i < animationCount ; i ++ )
			{
				JsonObject face = Face( faces, reader.ReadByte(), reader.ReadByte(), reader.ReadByte() ) ;
				reader.ReadByte() ;
				face[ "animation" ] = texts[ reader.ReadUInt16() ] ;
			}

			var list = new JsonArray() ;
			foreach( JsonObject face in faces.Values )
			{
				list.Add( face ) ;
			}
			output[ "faces" ] = list ;
			output[ "environments" ] = JsonNode.Parse( Encoding.UTF8.GetString( reader.ReadBytes( ( int )reader.ReadUInt32() ) ) ) ;
			int screenSize = ( int )reader.ReadUInt32() ;
			if( screenSize > 0 )
			{
				output[ "screen" ] = JsonNode.Parse( Encoding.UTF8.GetString( reader.ReadBytes( screenSize ) ) ) ;
			}
			if( reader.BaseStream.Position != data.Length - 4 )
			{
				throw new InvalidDataException( "長さが合いません" ) ;
			}
			return output ;
		}

		private static JsonObject Face( SortedDictionary<int, JsonObject> faces, int x, int y, int place )
		{
			int key = ( y << 16 ) | ( x << 8 ) | place ;
			if( !faces.TryGetValue( key, out JsonObject? face ) )
			{
				face = new JsonObject { [ "at" ] = new JsonArray( x, y ), [ "face" ] = m_places[ place ] } ;
				faces.Add( key, face ) ;
			}
			return face ;
		}

		private static JsonObject ReadSlots( BinaryReader reader, string[] texts )
		{
			var slots = new JsonObject() ;
			foreach( string kind in m_kinds )
			{
				var items = new JsonArray() ;
				int count = reader.ReadByte() ;
				for( int i = 0 ; i < count ; i ++ )
				{
					string part = texts[ reader.ReadUInt16() ] ;
					string door = kind == "wall" ? texts[ reader.ReadUInt16() ] : "" ;
					ushort animation = reader.ReadUInt16() ;
					if( door == "" && animation == Inherit )
					{
						items.Add( part ) ;
						continue ;
					}

					var entry = new JsonObject { [ "part" ] = part } ;
					if( door != "" )
					{
						entry[ "door" ] = door ;
					}
					if( animation != Inherit )
					{
						entry[ "animation" ] = texts[ animation ] ;
					}
					items.Add( entry ) ;
				}
				slots[ kind ] = items ;
			}
			return slots ;
		}

		private static void ReadCells( BinaryReader reader, int width, int height, JsonObject output, SortedDictionary<int, JsonObject> faces )
		{
			var rows = new Dictionary<string, JsonArray>() ;
			foreach( var item in m_bits )
			{
				rows[ item.Name ] = new JsonArray() ;
			}

			for( int y = 0 ; y < height ; y ++ )
			{
				var lines = new StringBuilder[ m_bits.Length ] ;
				for( int i = 0 ; i < lines.Length ; i ++ )
				{
					lines[ i ] = new StringBuilder( width ) ;
				}
				for( int x = 0 ; x < width ; x ++ )
				{
					ulong cell = reader.ReadUInt64() ;
					for( int i = 0 ; i < m_bits.Length ; i ++ )
					{
						int value = ( int )( cell >> m_bits[ i ].Shift ) & ( ( 1 << m_bits[ i ].Size ) - 1 ) ;
						lines[ i ].Append( m_bits[ i ].Name == "cells" ? "#."[ value ] : "0123456789ABCDEF"[ value ] ) ;
					}
					for( int i = 0 ; i < 4 ; i ++ )
					{
						int passable = ( int )( cell >> ( 45 + 2 * i ) ) & 3 ;
						if( passable != 0 )
						{
							Face( faces, x, y, 2 + i )[ "passable" ] = passable == 1 ;
						}
					}
				}
				for( int i = 0 ; i < lines.Length ; i ++ )
				{
					rows[ m_bits[ i ].Name ].Add( lines[ i ].ToString() ) ;
				}
			}

			foreach( var item in rows )
			{
				output[ item.Key ] = item.Value ;
			}
		}

		private static JsonArray ReadProps( BinaryReader reader, uint count, string[] texts )
		{
			var props = new JsonArray() ;
			for( uint i = 0 ; i < count ; i ++ )
			{
				int x = reader.ReadByte() ;
				int y = reader.ReadByte() ;
				int slot = reader.ReadByte() ;
				int anchor = reader.ReadByte() ;
				var offset = new JsonArray( reader.ReadInt16() / 100.0, reader.ReadInt16() / 100.0, reader.ReadInt16() / 100.0 ) ;
				double rotation = reader.ReadUInt16() / 10.0 ;
				double scale = reader.ReadUInt16() / 10000.0 ;
				ushort animation = reader.ReadUInt16() ;

				var prop = new JsonObject
				{
					[ "slot" ] = slot,
					[ "at" ] = new JsonArray( x, y ),
					[ "anchor" ] = m_places[ anchor ],
					[ "offset" ] = offset,
					[ "rotation" ] = rotation,
					[ "scale" ] = scale
				} ;
				if( animation != Inherit )
				{
					prop[ "animation" ] = texts[ animation ] ;
				}
				props.Add( prop ) ;
			}

			// 傾いた置物の姿勢
			uint postureCount = reader.ReadUInt32() ;
			for( uint i = 0 ; i < postureCount ; i ++ )
			{
				int index = ( int )reader.ReadUInt32() ;
				props[ index ]![ "posture" ] = new JsonArray( reader.ReadInt16() / 10000.0, reader.ReadInt16() / 10000.0, reader.ReadInt16() / 10000.0, reader.ReadInt16() / 10000.0 ) ;
			}
			return props ;
		}
	}
}
