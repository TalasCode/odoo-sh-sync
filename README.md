# Odoo.sh Sync Module

Synchronize data from your local Odoo to Odoo.sh (Cloud) with automatic daily scheduling.

## Features

- **One-way Sync**: Syncs data from local Odoo to Odoo.sh
- **Multi-Company Support**: Sync multiple companies to Odoo.sh (all companies preserve their IDs)
- **Scheduled Sync**: Automatic daily sync at midnight (configurable)
- **Manual Sync**: Trigger sync manually on-demand
- **Change Detection**: Only syncs records changed since last sync
- **Batch Processing**: Handles large datasets efficiently
- **Duplicate Handling**: Merge duplicates or create new records
- **Comprehensive Logging**: Track all sync activities with detailed logs
- **Connection Testing**: Test Odoo.sh connection before syncing

## Installation

1. Copy the `odoo_sh_sync` folder to your addons directory
2. Update your app list in Odoo
3. Install the module through Apps > Odoo.sh Sync

## Configuration

### Step 1: Create Sync Configuration

1. Go to **Settings > Odoo.sh Sync > Sync Configurations**
2. Click **Create** to add a new configuration
3. Fill in the following:

#### Odoo.sh Connection
- **Odoo.sh URL**: Your Odoo.sh project URL (e.g., `https://myproject.odoo.sh`)
- **Database Name**: Your Odoo.sh database name
- **Username**: Your Odoo.sh login username
- **Password**: Your Odoo.sh login password

#### Local Companies
- Select all local companies that should sync to Odoo.sh
- Each company syncs with its original ID (Company 1 → Company 1, Company 2 → Company 2, etc.)

#### Models to Sync
- Enter model names one per line.
- Current supported models:
  - `res.company`
  - `res.partner`
  - `product.category`
  - `product.template`
  - `product.product`
- Do not add `sale.order`, `stock.picking`, or `account.move` yet. Those models need extra relationship handling before they can be safely synced.

#### Schedule & Options
- **Sync Time**: Hour of day for automatic sync (0 = midnight, 12 = noon, etc.)
- **Merge Duplicates**: Enable to update existing records (based on external reference) or create new ones
- **Batch Size**: Number of records to sync per batch (default: 100)
- **Sync Responsible Users**: Preserve responsible-user fields on synced business records
- **Fallback Remote User Login**: Remote user login used when a local user does not exist on Odoo.sh
- **Fallback Remote User Name**: Optional display-name fallback if login matching is not enough
- **Users To Sync As Unknown**: A simple list of local users that should always be assigned to the fallback remote user
- **Per-User Rules**: Explicitly decide which local users keep their real identity and which ones always sync as `Unknown`

### Step 2: Test Connection

1. In the configuration form, click **Test Connection**
2. A notification will confirm if the connection is successful
3. Fix any credentials or URL issues if the test fails

### Step 3: Initial Sync

1. Go to **Settings > Odoo.sh Sync > Sync Now (Manual)**
2. Select your configuration
3. Click **Sync Now** to trigger the initial sync
4. Monitor progress in **Sync History** logs

## Usage

### Automatic Sync

Once configured and installed, the module will automatically sync your data daily at the scheduled time (default: midnight).

### Manual Sync

To manually trigger a sync:

1. Go to **Settings > Odoo.sh Sync > Sync Now (Manual)**
2. Select the configuration
3. Click **Sync Now**

### Monitoring Sync Activity

View sync history and logs:

1. Go to **Settings > Odoo.sh Sync > Sync History**
2. Review sync results:
   - **Status**: Success, Error, or Partial Success
   - **Total Records**: Amount of records processed
   - **Success/Error Count**: Breakdown of successful vs. failed records
   - **Details**: Model names synced and record counts
   - **Error Log**: Details of any errors encountered

## Multi-Company Setup

If you have multiple companies with different IDs:
- **Company 1** (Beirut Branch)
- **Company 2** (Damascus Branch)
- **Company 3** (Aleppo Branch)

Setup:
- Create a sync configuration
- Select all three companies in **Local Companies to Sync**
- All data syncs to Odoo.sh preserving the company IDs
- Your Odoo.sh instance must have the same company IDs (1, 2, 3) already set up

**Result**:
- Company 1 data syncs to Company 1 on Odoo.sh
- Company 2 data syncs to Company 2 on Odoo.sh
- Company 3 data syncs to Company 3 on Odoo.sh

## How Sync Works

### Change Detection
- The module tracks the last sync time
- On each sync, it queries for records modified since the last sync
- Only changed records are synced (improves performance)

### Data Mapping
- Records are synced as-is to Odoo.sh with all original data preserved
- Each record gets an external reference (`external_ref`) for duplicate tracking
- Related records are synced together to maintain relationships
- Responsible users are matched on the target by `login` first, then by `name`
- If a local user does not exist on the target, the record is assigned to the configured fallback remote user

### User Ownership Mapping
- The module does not try to preserve low-level audit fields like `create_uid` or `write_uid`
- It does preserve business ownership fields such as:
  - partner salesperson (`res.partner.user_id`)
  - sales order salesperson (`sale.order.user_id`)
  - purchase order buyer (`purchase.order.user_id`)
  - stock picking responsible user (`stock.picking.user_id`)
  - invoice salesperson (`account.move.invoice_user_id`)
  - POS order user (`pos.order.user_id`)
- This lets you keep 4 matching users on Odoo.sh and route the rest of the records to one fallback user like `Unknown`
- Admins can define per-user rules in the sync configuration:
  - Or use the simpler `Users To Sync As Unknown` list when they only need to force some local users to `Unknown`
  - `Match Same User`: keep the real user if a matching remote user exists
  - `Use Fallback User`: always route this local user to the fallback user such as `Unknown`
  - `Use Specific Remote User`: force this local user to a specific remote login or remote user name

### Simple Example
```
LOCAL ODOO:
├─ Company 1 (Branch Beirut)
│  └─ Order #1001: Customer "ABC Corp"
├─ Company 2 (Branch Damascus)
│  └─ Order #1002: Customer "XYZ Ltd"

ODOO.SH (After Sync):
├─ Company 1 (Branch Beirut)
│  └─ Order #1001: Customer "ABC Corp"
├─ Company 2 (Branch Damascus)
│  └─ Order #1002: Customer "XYZ Ltd"
```

Company IDs stay the same - no merging!

### Duplicate Handling
- If **Merge Duplicates** is enabled:
  - The system searches for existing records by external reference
  - If found, the record is updated (overwrite existing data)
  - If not found, a new record is created
- If disabled:
  - All records are created as new (may create duplicates)

### Batch Processing
- Large datasets are processed in configurable batches
- Default batch size: 100 records per batch
- Improves performance and prevents timeouts

## Supported Models

The module currently supports:
- `res.company` - Companies
- `res.partner` - Contacts/Customers
- `product.category` - Product Categories
- `product.template` - Products
- `product.product` - Product Variants

Models like `sale.order`, `stock.picking`, and `account.move` are intentionally not enabled yet. They depend on products, partners, taxes, journals, stock locations, warehouses, and accounting configuration, so they should be added in later stages.

## Troubleshooting

### Connection Failed
- Verify Odoo.sh URL is correct
- Check username and password are correct
- Ensure the user has API access rights on Odoo.sh
- Test connection in the configuration form

### Sync Shows Errors
- Check the Error Log in the sync history
- Verify field mappings are compatible
- Ensure target company exists on Odoo.sh
- Check that all required fields are present in both systems

### No Data Being Synced
- Verify record modification dates are after the last sync
- Check if models are correctly spelled in **Models to Sync**
- Ensure local companies are selected in **Local Companies to Sync**
- Check sync logs for any error messages

### Performance Issues
- Reduce **Batch Size** if sync times out
- Increase batch size if sync is very slow
- Consider running sync during off-peak hours

## API Reference

### Manual Sync via Code

```python
sync_engine = self.env['odoo.sh.sync.engine']
config = self.env['odoo.sh.sync.config'].search([('name', '=', 'MyConfig')])[0]
sync_engine.execute_sync(config.id)
```

### Schedule Custom Sync Time

Edit the `ir_cron.xml` file to adjust the scheduled action timing.

## Security

- Odoo.sh passwords are stored securely in the database
- Only System Administrators can create/edit sync configurations
- Regular users can view sync history (read-only)
- API connections use secure HTTPS by default

## Support

For issues or questions:
1. Check the sync logs for error messages
2. Review the configuration settings
3. Test the connection
4. Check Odoo.sh database for any validation errors

## License

LGPL-3

## Author

BeitBeirut Development Team
